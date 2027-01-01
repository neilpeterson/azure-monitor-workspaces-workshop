import copy
import json
from pathlib import Path
import sys
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import runtime
from runtime_manifests import render


@pytest.fixture
def inputs():
    identity = "11111111-2222-3333-4444-555555555555"
    config = {"network": {"ingressIpAddress": "10.42.0.20"}}
    state = {
        "network": {"apimSubnetPrefix": "10.42.4.0/24"},
        "images": {service: f"example.azurecr.io/{service}@sha256:" + "a" * 64
                   for service in ("inventory", "catalog")},
        "monitoring": {"applicationInsightsConnectionString": "InstrumentationKey=test"},
        "sql": {"sqlServerFqdn": "example.database.windows.net", "sqlPrivateEndpointIp": "10.42.5.10",
                "inventoryDatabaseName": "inventory", "catalogDatabaseName": "catalog",
                "inventoryIdentityClientId": identity, "catalogIdentityClientId": "22222222-2222-3333-4444-555555555555"},
    }
    return config, state


def test_render_hardening_and_dependency_isolation(inputs):
    items = render(*inputs)["items"]
    for obj in (o for o in items if o["kind"] == "Deployment"):
        pod = obj["spec"]["template"]["spec"]
        assert not pod["automountServiceAccountToken"]
        assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"
        container = pod["containers"][0]
        assert container["securityContext"]["readOnlyRootFilesystem"]
        assert container["securityContext"]["capabilities"]["drop"] == ["ALL"]
        assert container["startupProbe"]["httpGet"]["path"] == "/healthz"
        assert container["readinessProbe"]["timeoutSeconds"] >= 25
        assert container["readinessProbe"]["httpGet"]["path"] == "/readyz"
        assert container["volumeMounts"] == [{"name": "tmp", "mountPath": "/tmp"}]
    maps = {o["metadata"]["name"]: o["data"] for o in items if o["kind"] == "ConfigMap"}
    assert maps["inventory-api"]["DATABASE_INIT_MODE"] == "runtime"
    assert maps["inventory-api"]["CATALOG_URL"] == "http://catalog-api:8080"
    assert "CATALOG_URL" not in maps["catalog-api"]
    policies = {o["metadata"]["name"]: o["spec"] for o in items if o["kind"] == "NetworkPolicy"}
    assert policies["default-deny"]["ingress"] == policies["default-deny"]["egress"] == []
    assert policies["catalog-api-ingress"]["ingress"][0]["from"] == [
        {"podSelector": {"matchLabels": {"app": "inventory-api"}}}]
    sql_rules = [r for r in policies["catalog-api-egress"]["egress"]
                 if r["ports"] == [{"protocol": "TCP", "port": 1433}]]
    assert sql_rules[0]["to"] == [{"ipBlock": {"cidr": "10.42.5.10/32"}}]
    assert not any("podSelector" in peer for r in policies["catalog-api-egress"]["egress"]
                   for peer in r["to"] if "namespaceSelector" not in peer)


def test_gateway_is_private_apim_only_http_and_local_probes(inputs):
    items = render(*inputs)["items"]
    gateway = next(o for o in items if o["kind"] == "Gateway")["spec"]
    assert gateway["gatewayClassName"] == "approuting-istio"
    assert gateway["listeners"] == [{"name": "http", "port": 80, "protocol": "HTTP",
                                     "allowedRoutes": {"namespaces": {"from": "Same"}}}]
    annotations = gateway["infrastructure"]["annotations"]
    assert annotations["service.beta.kubernetes.io/azure-load-balancer-internal"] == "true"
    assert annotations["service.beta.kubernetes.io/azure-load-balancer-ipv4"] == "10.42.0.20"
    options = json.loads(next(o for o in items if o["metadata"]["name"] == "gateway-options")["data"]["service"])
    assert options["spec"] == {"loadBalancerSourceRanges": ["10.42.4.0/24"], "externalTrafficPolicy": "Local"}
    assert all(v is None for v in options["metadata"]["annotations"].values())
    route = next(o for o in items if o["kind"] == "HTTPRoute")
    assert route["spec"]["rules"][0]["backendRefs"] == [{"name": "inventory-api", "port": 8080}]


@pytest.fixture
def public_inputs(inputs):
    config, state = inputs
    config["network"] = {"privateNetworkingEnabled": False}
    state["network"] = {"privateNetworkingEnabled": False}
    state["sql"]["sqlPrivateEndpointIp"] = ""
    state["aks"] = {"clusterName": "test-cluster", "gatewayPublicIpAddress": "8.8.4.4",
                    "gatewayPublicIpName": "pip-test-gateway", "gatewayPublicIpResourceGroup": "rg-test"}
    state["apim"] = {"publicIpAddresses": ["8.8.8.8"]}
    return config, state


def test_public_gateway_is_apim_only_and_sql_egress_uses_public_tls(public_inputs):
    items = render(*public_inputs)["items"]
    gateway = next(o for o in items if o["kind"] == "Gateway")["spec"]
    annotations = gateway["infrastructure"]["annotations"]
    assert annotations["service.beta.kubernetes.io/azure-load-balancer-internal"] == "false"
    assert annotations["service.beta.kubernetes.io/azure-pip-name"] == "pip-test-gateway"
    assert annotations["service.beta.kubernetes.io/azure-load-balancer-resource-group"] == "rg-test"
    options = json.loads(next(o for o in items if o["metadata"]["name"] == "gateway-options")["data"]["service"])
    assert options["spec"] == {"loadBalancerSourceRanges": ["8.8.8.8/32"], "externalTrafficPolicy": "Local"}
    policies = {o["metadata"]["name"]: o["spec"] for o in items if o["kind"] == "NetworkPolicy"}
    assert policies["gateway-ingress"]["ingress"][0]["from"] == [{"ipBlock": {"cidr": "8.8.8.8/32"}}]
    for service in ("inventory", "catalog"):
        rule = next(r for r in policies[service + "-api-egress"]["egress"]
                    if r["ports"] == [{"protocol": "TCP", "port": 1433}])
        assert rule["to"][0]["ipBlock"]["cidr"] == "0.0.0.0/0"
        assert "10.0.0.0/8" in rule["to"][0]["ipBlock"]["except"]
    assert all(o["spec"]["type"] == "ClusterIP" for o in items if o["kind"] == "Service")


@pytest.mark.parametrize("sources", [[], None, ["0.0.0.0"], ["10.0.0.1"], ["8.8.8.0/24"]])
def test_public_gateway_never_falls_back_to_unrestricted_ingress(public_inputs, sources):
    config, state = public_inputs
    state["apim"]["publicIpAddresses"] = sources
    with pytest.raises(ValueError):
        render(config, state)


def test_render_rejects_network_mode_mismatch(public_inputs):
    config, state = public_inputs
    state["network"]["privateNetworkingEnabled"] = True
    with pytest.raises(ValueError, match="mode"):
        render(config, state)


@pytest.mark.parametrize("unsafe", [False, True])
def test_public_apply_verifies_actual_gateway_restrictions(public_inputs, monkeypatch, unsafe):
    config, state = public_inputs
    items = render(config, state)["items"]
    annotations = next(o for o in items if o["kind"] == "Gateway")["spec"]["infrastructure"]["annotations"]
    service = {"metadata": {"annotations": annotations},
               "status": {"loadBalancer": {"ingress": [{"ip": "8.8.4.4"}]}},
               "spec": {"loadBalancerSourceRanges": ["0.0.0.0/0"] if unsafe else ["8.8.8.8/32"],
                        "externalTrafficPolicy": "Local", "ports": [{"port": 80}, {"port": 15021}]}}
    cluster = MagicMock()
    def call(*args, **kwargs):
        if args[:2] == ("get", "service"):
            return json.dumps(service)
        if args[:2] == ("get", "httproute"):
            return json.dumps({"status": {"parents": [{"conditions": [
                {"type": name, "status": "True"} for name in ("Accepted", "ResolvedRefs")]}]}})
        return ""
    cluster.call.side_effect = call
    monkeypatch.setattr(runtime, "Cluster", lambda *a: cluster)
    if unsafe:
        with pytest.raises(RuntimeError, match="APIM-only"):
            runtime.apply(config, state)
    else:
        assert runtime.apply(config, state)["gatewayIp"] == "8.8.4.4"


def test_managed_gateway_satisfies_namespace_seccomp_requirement(inputs):
    items = render(*inputs)["items"]
    namespace = next(o for o in items if o["kind"] == "Namespace")
    assert namespace["metadata"]["labels"]["pod-security.kubernetes.io/enforce"] == "restricted"
    options = next(o for o in items if o["metadata"]["name"] == "gateway-options")["data"]
    pod = json.loads(options["deployment"])["spec"]["template"]["spec"]
    assert pod["securityContext"]["seccompProfile"]["type"] == "RuntimeDefault"


@pytest.mark.parametrize("change", ["namespace", "image", "public-ip", "source-range", "placeholder"])
def test_render_rejects_unsafe_or_unresolved_inputs(inputs, change):
    config, state = copy.deepcopy(inputs)
    if change == "namespace":
        config["runtime"] = {"namespace": "default"}
    elif change == "image":
        state["images"]["inventory"] = "example.azurecr.io/inventory:latest"
    elif change == "public-ip":
        config["network"]["ingressIpAddress"] = "8.8.8.8"
    elif change == "source-range":
        state["network"]["apimSubnetPrefix"] = "0.0.0.0/0"
    else:
        state["sql"]["sqlServerFqdn"] = "<SQL_SERVER>"
    with pytest.raises(ValueError):
        render(config, state)


def test_cli_without_execute_never_contacts_external_systems(inputs, tmp_path, monkeypatch, capsys):
    config, state = inputs
    paths = []
    for name, content in (("config", config), ("state", state)):
        path = tmp_path / (name + ".json")
        path.write_text(json.dumps(content))
        paths.append(str(path))
    monkeypatch.setattr(runtime, "run", lambda *a, **k: pytest.fail("Unexpected external command"))
    for command in ("render", "apply", "bootstrap", "fault", "reset", "smoke", "traffic"):
        assert runtime.main([command, "--config", paths[0], "--state", paths[1]]) == 0
        assert json.loads(capsys.readouterr().out)


def test_namespace_guard_refuses_unowned_namespace(monkeypatch):
    cluster = object.__new__(runtime.Cluster)
    monkeypatch.setattr(cluster, "call", lambda *a, **k: '{"metadata":{"labels":{}}}')
    with pytest.raises(ValueError, match="ownership"):
        cluster.guard_namespace()


def test_fault_uses_only_named_deployment_and_bounded_rollout(monkeypatch):
    calls = []
    cluster = object.__new__(runtime.Cluster)
    monkeypatch.setattr(cluster, "call", lambda *a, **k: calls.append(a) or "")
    monkeypatch.setattr(cluster, "guard_namespace", lambda: None)
    monkeypatch.setattr(runtime, "Cluster", lambda expected_cluster, protected_clusters=(): cluster)
    runtime.fault({"aks": {"clusterName": "test-cluster"}}, "catalog", 1, 0)
    assert calls == [
        ("set", "env", "deployment/catalog-api", "FAULT_ERROR_RATE=1", "FAULT_LATENCY_MS=0"),
        ("rollout", "status", "deployment/catalog-api", "--timeout=300s")]


def test_smoke_restores_stock_and_uses_no_unpublished_probes(monkeypatch):
    calls = []
    def fake_request(url, path, payload=None):
        calls.append((path, payload))
        if payload:
            return 201, {"delta": payload["delta"], "on_hand_after": 121 if payload["delta"] == 1 else 120}
        return 200, {}
    monkeypatch.setattr(runtime, "request", fake_request)
    assert runtime.smoke("https://example.test/api")["stockRestored"]
    assert [p["delta"] for _, p in calls if p] == [1, -1]
    assert not any(path in {"/healthz", "/readyz"} for path, _ in calls)


def test_bounded_traffic_exercises_catalog_and_compensates_stock(monkeypatch):
    calls = []
    monkeypatch.setattr(runtime, "request", lambda url, path, payload=None:
                        (calls.append((path, payload)) or (201 if payload else 200, {})))
    result = runtime.traffic("https://example.test", 2, 0)
    assert result["statuses"] == {"200": 2, "adjustment:201": 4}
    assert len(calls) == 6
    assert sum(body["delta"] for _, body in calls if body) == 0


def test_traffic_stops_if_compensation_fails(monkeypatch):
    statuses = iter([200, 201, 503])
    monkeypatch.setattr(runtime, "request", lambda *a, **k: (next(statuses), {}))
    with pytest.raises(RuntimeError, match="compensating"):
        runtime.traffic("https://example.test", 10, 0)


def test_timed_traffic_finishes_compensation_even_after_deadline(monkeypatch):
    clock = [0]
    calls = []
    def request(url, path, payload=None):
        clock[0] += 1
        calls.append(payload)
        return (201 if payload else 200), {}
    monkeypatch.setattr(runtime, "request", request)
    monkeypatch.setattr(runtime.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(runtime.time, "sleep", lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    result = runtime.traffic("https://example.test", 30, 5, duration=1)
    assert result["iterations"] == 1
    assert [body["delta"] for body in calls if body] == [1, -1]


@pytest.mark.parametrize("duration,interval", [(-1, 5), (3601, 5), (900, 0), (900, 1)])
def test_timed_traffic_rejects_unbounded_or_excessive_request_rates(monkeypatch, duration, interval):
    monkeypatch.setattr(runtime, "request", lambda *a, **k: pytest.fail("Unexpected request"))
    with pytest.raises(ValueError, match="duration"):
        runtime.traffic("https://example.test", 30, interval, duration)


def test_requests_do_not_send_credentials_even_if_old_token_is_set(monkeypatch):
    monkeypatch.setenv("LAB_BEARER_TOKEN", "unused-test-token")
    opener = MagicMock()
    response = opener.open.return_value.__enter__.return_value
    response.status = 200
    response.read.return_value = '{"on_hand": 120}'
    monkeypatch.setattr(runtime.urllib.request, "build_opener", lambda *handlers: opener)
    assert runtime.request("https://example.test", "/stock/SKU-1001") == (200, {"on_hand": 120})
    request = opener.open.call_args.args[0]
    assert not request.has_header("Authorization")
    assert not request.has_header("Ocp-apim-subscription-key")


def test_context_must_match_isolated_cluster_state(tmp_path, monkeypatch):
    config = tmp_path / "kubeconfig"
    config.write_text("test")
    monkeypatch.setenv("KUBECONFIG", str(config))
    monkeypatch.setenv("KUBE_CONTEXT", "workshop")
    monkeypatch.setattr(runtime.Cluster, "call", lambda *a, **k: json.dumps({
        "contexts": [{"name": "workshop", "context": {"cluster": "another-cluster"}}]}))
    with pytest.raises(ValueError, match="does not match"):
        runtime.Cluster("expected-cluster")


@pytest.mark.parametrize("context", ["workshop", "AKS-SHARED-MONITORING-admin"])
def test_configured_shared_cluster_is_protected(tmp_path, monkeypatch, context):
    kubeconfig = tmp_path / "kubeconfig"
    kubeconfig.write_text("test")
    monkeypatch.setenv("KUBECONFIG", str(kubeconfig))
    monkeypatch.setenv("KUBE_CONTEXT", context)
    calls = []
    monkeypatch.setattr(runtime.Cluster, "call", lambda *a, **k:
                        calls.append(a[1:]) or json.dumps({
                            "contexts": [{"name": context, "context": {"cluster": "aks-shared-monitoring"}}]}))
    with pytest.raises(ValueError, match="shared AKS"):
        runtime.Cluster("aks-shared-monitoring", ["aks-shared-monitoring"])
    assert all(args[:2] == ("config", "view") for args in calls)


@pytest.mark.parametrize("protected", ["aks-shared", [""], [None], ["<CLUSTER_NAME>"]])
def test_invalid_cluster_exclusions_fail_closed(protected):
    with pytest.raises(ValueError, match="protectedClusterNames"):
        runtime.Cluster("lab-cluster", protected)


@pytest.mark.parametrize("url", ["http://example.com", "https://user:pass@example.com", "https://example.com/?token=x"])
def test_url_rejects_credentials_and_public_plaintext(url):
    with pytest.raises(ValueError):
        runtime.check_url(url)
