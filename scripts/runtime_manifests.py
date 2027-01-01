"""Generate Kubernetes JSON (also valid YAML), with no cluster or Azure calls."""

import hashlib
import ipaddress
import json
import re
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OWNER = {"app.kubernetes.io/part-of": "health-model-lab"}
NAMESPACE = "inventory"
GATEWAY = "inventory-gateway"
GATEWAY_SELECTOR = {"gateway.networking.k8s.io/gateway-name": GATEWAY}


def required(data, key):
    value = data.get(key)
    if not isinstance(value, str) or not value or "<" in value or ">" in value:
        raise ValueError(f"Missing or unresolved configuration: {key}")
    return value


def private_ip(value):
    address = ipaddress.IPv4Address(value)
    if not any(address in ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
        raise ValueError("Expected an RFC1918 private IPv4 address")
    return str(address)


def public_ip(value):
    address = ipaddress.IPv4Address(value)
    if not address.is_global:
        raise ValueError("Expected a public IPv4 address")
    return str(address)


def gateway_settings(config, state):
    private = config.get("network", {}).get("privateNetworkingEnabled", True)
    if type(private) is not bool or private != state["network"].get("privateNetworkingEnabled", True):
        raise ValueError("Networking mode must match the deployed network outputs")
    if private:
        source = str(ipaddress.IPv4Network(required(state["network"], "apimSubnetPrefix"), strict=True))
        if ipaddress.ip_network(source).prefixlen < 24:
            raise ValueError("APIM source subnet must be /24 or narrower")
        private_ip(source.split("/")[0])
        address = private_ip(required(config["network"], "ingressIpAddress"))
        if ("aksSubnetPrefix" in state["network"]
                and ipaddress.ip_address(address) not in ipaddress.ip_network(state["network"]["aksSubnetPrefix"])):
            raise ValueError(f"{address} is outside aksSubnetPrefix")
        return address, [source], {
            "service.beta.kubernetes.io/azure-load-balancer-internal": "true",
            "service.beta.kubernetes.io/azure-load-balancer-ipv4": address,
        }
    sources = state.get("apim", {}).get("publicIpAddresses")
    if not isinstance(sources, list) or not sources:
        raise ValueError("Public ingress requires APIM's dedicated public IP addresses")
    sources = sorted({public_ip(value) + "/32" for value in sources})
    aks = state["aks"]
    return public_ip(required(aks, "gatewayPublicIpAddress")), sources, {
        "service.beta.kubernetes.io/azure-load-balancer-internal": "false",
        "service.beta.kubernetes.io/azure-pip-name": required(aks, "gatewayPublicIpName"),
        "service.beta.kubernetes.io/azure-load-balancer-resource-group": required(aks, "gatewayPublicIpResourceGroup"),
    }


def object_(kind, name, api="v1", **fields):
    return {"apiVersion": api, "kind": kind,
            "metadata": {"name": name, "namespace": NAMESPACE, "labels": dict(OWNER)}, **fields}


def selector(labels):
    return {"podSelector": {"matchLabels": labels}}


def policy(name, labels, **rules):
    return object_("NetworkPolicy", name, "networking.k8s.io/v1", spec={
        **selector(labels), "policyTypes": list(k.title() for k in rules), **rules})


def render(config, state):
    runtime = config.get("runtime", {})
    if runtime.get("namespace", NAMESPACE) != NAMESPACE:
        raise ValueError("Only the dedicated inventory namespace is supported")
    sql = state["sql"]
    network = state["network"]
    if required(sql, "catalogIdentityClientId") == required(sql, "inventoryIdentityClientId"):
        raise ValueError("Services must have separate workload identities")
    if required(sql, "catalogDatabaseName") == required(sql, "inventoryDatabaseName"):
        raise ValueError("Services must have separate databases")
    if required(state["images"], "catalog") == required(state["images"], "inventory"):
        raise ValueError("Catalog and Inventory must use distinct container images")
    _, apim_sources, gateway_annotations = gateway_settings(config, state)
    private = config.get("network", {}).get("privateNetworkingEnabled", True)
    public_destinations = {"cidr": "0.0.0.0/0", "except":
                          ["10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16",
                           "127.0.0.0/8", "100.64.0.0/10", "168.63.129.16/32"]}
    sql_destinations = public_destinations
    if private:
        sql_ip = private_ip(required(sql, "sqlPrivateEndpointIp"))
        if ("privateEndpointSubnetPrefix" in network
                and ipaddress.ip_address(sql_ip) not in ipaddress.ip_network(network["privateEndpointSubnetPrefix"])):
            raise ValueError(f"{sql_ip} is outside privateEndpointSubnetPrefix")
        sql_destinations = {"cidr": sql_ip + "/32"}
    server = required(sql, "sqlServerFqdn")
    if not re.fullmatch(r"[a-z0-9-]+\.database\.windows\.net", server):
        raise ValueError("sqlServerFqdn must be an Azure SQL hostname")
    items = [json.loads((ROOT / "k8s/namespace.json").read_text())]
    # The managed gateway uses namespace-scoped policies too, so its xDS control
    # plane and health port are explicitly allowed below.
    items.append(policy("default-deny", {}, ingress=[], egress=[]))
    dns = {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "kube-system"}},
                   "podSelector": {"matchLabels": {"k8s-app": "kube-dns"}}}],
           "ports": [{"protocol": "UDP", "port": 53}, {"protocol": "TCP", "port": 53}]}
    for service in ("catalog", "inventory"):
        name = service + "-api"
        labels = {"app": name, **OWNER}
        client_id = str(uuid.UUID(required(sql, service + "IdentityClientId")))
        image = required(state.get("images", {}), service)
        if not re.fullmatch(r"[a-zA-Z0-9./:_-]+@sha256:[a-f0-9]{64}", image):
            raise ValueError(f"{service}Image must be an immutable sha256 image reference")
        account = object_("ServiceAccount", name, automountServiceAccountToken=False)
        account["metadata"]["annotations"] = {"azure.workload.identity/client-id": client_id}
        items.append(account)
        env = {
            "SQL_SERVER": server, "SQL_DATABASE": required(sql, service + "DatabaseName"),
            "DATABASE_INIT_MODE": "runtime", "SEED_SAMPLE_DATA": "false",
            "APPLICATIONINSIGHTS_CONNECTION_STRING": required(state["monitoring"], "applicationInsightsConnectionString"),
            "OTEL_SERVICE_NAME": name, "OTEL_TRACES_SAMPLER": "always_on",
            "OTEL_PYTHON_FASTAPI_EXCLUDED_URLS": "healthz",
            "PYTHONDONTWRITEBYTECODE": "1", "HOME": "/tmp",
            "FAULT_LATENCY_MS": "0", "FAULT_ERROR_RATE": "0",
        }
        if service == "inventory":
            env["CATALOG_URL"] = "http://catalog-api:8080"
        items.append(object_("ConfigMap", name, data=env))
        container = {
            "name": name, "image": image, "imagePullPolicy": "IfNotPresent",
            "ports": [{"name": "http", "containerPort": 8080}],
            "envFrom": [{"configMapRef": {"name": name}}],
            "resources": {"requests": {"cpu": "100m", "memory": "256Mi"},
                          "limits": {"cpu": "1", "memory": "512Mi"}},
            "securityContext": {"runAsNonRoot": True, "runAsUser": 10001, "runAsGroup": 10001,
                                "allowPrivilegeEscalation": False, "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]}},
            "volumeMounts": [{"name": "tmp", "mountPath": "/tmp"}],
            "startupProbe": {"httpGet": {"path": "/healthz", "port": "http"},
                             "periodSeconds": 5, "timeoutSeconds": 3, "failureThreshold": 24},
            "livenessProbe": {"httpGet": {"path": "/healthz", "port": "http"},
                              "periodSeconds": 15, "timeoutSeconds": 3, "failureThreshold": 3},
            "readinessProbe": {"httpGet": {"path": "/readyz", "port": "http"},
                               "periodSeconds": 65, "timeoutSeconds": 60, "failureThreshold": 2},
        }
        items.append(object_("Deployment", name, "apps/v1", spec={
            "replicas": 2, "revisionHistoryLimit": 3, "progressDeadlineSeconds": 300,
            "selector": {"matchLabels": {"app": name}},
            "template": {"metadata": {"labels": {**labels, "azure.workload.identity/use": "true"},
                                      "annotations": {"health-model-lab/config-hash":
                                          hashlib.sha256(json.dumps(env, sort_keys=True).encode()).hexdigest()}},
                         "spec": {"serviceAccountName": name, "automountServiceAccountToken": False,
                                  "securityContext": {"seccompProfile": {"type": "RuntimeDefault"},
                                                      "fsGroup": 10001, "runAsNonRoot": True},
                                  "terminationGracePeriodSeconds": 30, "containers": [container],
                                  "volumes": [{"name": "tmp", "emptyDir": {"sizeLimit": "128Mi"}}]}}}))
        items.append(object_("Service", name, spec={
            "type": "ClusterIP", "selector": {"app": name},
            "ports": [{"name": "http", "port": 8080, "targetPort": "http"}]}))
        items.append(object_("PodDisruptionBudget", name, "policy/v1",
                             spec={"minAvailable": 1, "selector": {"matchLabels": {"app": name}}}))
        source = GATEWAY_SELECTOR if service == "inventory" else {"app": "inventory-api"}
        items.append(policy(name + "-ingress", {"app": name}, ingress=[
            {"from": [selector(source)], "ports": [{"protocol": "TCP", "port": 8080}]}]))
        egress = [dns,
                  {"to": [{"ipBlock": sql_destinations}], "ports": [{"protocol": "TCP", "port": 1433}]},
                  # Standard NetworkPolicy cannot match Entra/Monitor FQDNs.
                  # Permit public HTTPS only, excluding private, metadata and pod ranges.
                  {"to": [{"ipBlock": public_destinations}],
                   "ports": [{"protocol": "TCP", "port": 443}]}]
        if service == "inventory":
            egress.append({"to": [selector({"app": "catalog-api"})],
                           "ports": [{"protocol": "TCP", "port": 8080}]})
        items.append(policy(name + "-egress", {"app": name}, egress=egress))

    # https://learn.microsoft.com/azure/aks/istio-gateway-api#configmap-customizations
    # Source ranges/externalTrafficPolicy are on the managed allowlist. Local
    # requires removing the add-on's Cluster-mode probe overrides.
    service_options = {"metadata": {"annotations": {
        f"service.beta.kubernetes.io/port_80_health-probe_{key}": None
        for key in ("port", "protocol", "request-path")}},
        "spec": {"loadBalancerSourceRanges": apim_sources, "externalTrafficPolicy": "Local"}}
    deployment_options = {"spec": {"template": {"spec": {
        "securityContext": {"seccompProfile": {"type": "RuntimeDefault"}}}}}}
    items.append(object_("ConfigMap", "gateway-options", data={
        "service": json.dumps(service_options), "deployment": json.dumps(deployment_options)}))
    items.append(object_("Gateway", GATEWAY, "gateway.networking.k8s.io/v1", spec={
        "gatewayClassName": "approuting-istio",
        "infrastructure": {
            "parametersRef": {"group": "", "kind": "ConfigMap", "name": "gateway-options"},
            "annotations": gateway_annotations},
        "listeners": [{"name": "http", "port": 80, "protocol": "HTTP",
                       "allowedRoutes": {"namespaces": {"from": "Same"}}}]}))
    items.append(object_("HTTPRoute", "inventory", "gateway.networking.k8s.io/v1", spec={
        "parentRefs": [{"name": GATEWAY, "sectionName": "http"}],
        "rules": [{"matches": [{"path": {"type": "PathPrefix", "value": "/"}}],
                   "backendRefs": [{"name": "inventory-api", "port": 8080}]}]}))
    items.append(policy("gateway-ingress", GATEWAY_SELECTOR, ingress=[
        {"from": [{"ipBlock": {"cidr": source}} for source in apim_sources], "ports": [{"protocol": "TCP", "port": 80}]},
        {"from": [{"ipBlock": {"cidr": "168.63.129.16/32"}}],
         "ports": [{"protocol": "TCP", "port": 15021}]}]))
    items.append(policy("gateway-egress", GATEWAY_SELECTOR, egress=[
        dns,
        {"to": [selector({"app": "inventory-api"})], "ports": [{"protocol": "TCP", "port": 8080}]},
        {"to": [{"namespaceSelector": {"matchLabels": {"kubernetes.io/metadata.name": "aks-istio-system"}}}],
         "ports": [{"protocol": "TCP", "port": 15012}]},
    ]))
    return {"apiVersion": "v1", "kind": "List", "items": items}
