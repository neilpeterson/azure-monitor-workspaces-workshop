#!/usr/bin/env python3
"""Offline rendering and explicitly guarded workshop runtime operations.

Inputs: --config resolved JSON; --state per-component unwrapped ARM outputs.
Images: state.images.catalog/inventory (immutable registry digest references).
Kubernetes mutations require --execute, KUBECONFIG and KUBE_CONTEXT.
No Azure resource creation, credential-context changes, or image publication.

Private-mode inputs for render/apply:
  config.network.ingressIpAddress; state.network.apimSubnetPrefix;
  state.sql.{sqlServerFqdn,sqlPrivateEndpointIp,inventoryDatabaseName,
  catalogDatabaseName,inventoryIdentityClientId,catalogIdentityClientId};
  state.monitoring.applicationInsightsConnectionString; state.images.
Public mode instead uses state.aks.gatewayPublicIp{Address,Name,ResourceGroup}
and state.apim.publicIpAddresses; no private endpoint IP or subnet is required.
Kubernetes actions additionally require state.aks.clusterName matching the
isolated kubeconfig cluster. config.runtime.namespace defaults to inventory
and no other namespace is permitted. Bootstrap needs only the SQL server,
database names and client IDs, Python 3.10+, ODBC 18 and az login as SQL admin.
Smoke/traffic use --url or config.runtime.url without caller credentials.
The standalone render/control CLI uses the Python 3.9+ standard library.
"""

import argparse
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from runtime_manifests import GATEWAY, NAMESPACE, OWNER, ROOT, gateway_settings, render, required


def run(command, *, payload=None, env=None, timeout=330):
    result = subprocess.run(command, input=payload, text=True, capture_output=True,
                            check=False, timeout=timeout, env=env)
    if result.returncode:
        raise RuntimeError(f"{command[0]} failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout


class Cluster:
    def __init__(self, expected_cluster, protected_clusters=()):
        if not isinstance(protected_clusters, (list, tuple)) or any(
                not isinstance(name, str) or not name.strip() or "<" in name or ">" in name
                for name in protected_clusters):
            raise ValueError("protectedClusterNames must be a list of resolved cluster names")
        protected_clusters = tuple(name.casefold() for name in protected_clusters)
        self.context = required(os.environ, "KUBE_CONTEXT")
        self.kubeconfig = Path(required(os.environ, "KUBECONFIG")).resolve()
        if not self.kubeconfig.is_file() or self.kubeconfig == Path.home() / ".kube/config":
            raise ValueError("Use a dedicated existing KUBECONFIG, not the shared default")
        if ":" in os.environ["KUBECONFIG"]:
            raise ValueError("KUBECONFIG must name exactly one isolated file")
        if any(name in self.context.casefold() for name in protected_clusters):
            raise ValueError("Refusing to mutate the existing shared AKS cluster")
        contexts = json.loads(self.call("config", "view", "-o", "json", namespaced=False))
        matching = [c for c in contexts.get("contexts", []) if c["name"] == self.context]
        if len(matching) != 1:
            raise ValueError("KUBE_CONTEXT must exist in the isolated KUBECONFIG")
        cluster_name = matching[0]["context"]["cluster"]
        if cluster_name != expected_cluster:
            raise ValueError("Kubeconfig cluster does not match state.aks.clusterName")
        if any(name in cluster_name.casefold() for name in protected_clusters):
            raise ValueError("Refusing to mutate the existing shared AKS cluster")

    def call(self, *args, payload=None, namespaced=True):
        command = ["kubectl", "--kubeconfig", str(self.kubeconfig),
                   "--context", self.context, "--request-timeout=45s"]
        if namespaced:
            command += ["--namespace", NAMESPACE]
        return run(command + list(args), payload=payload)

    def guard_namespace(self, allow_missing=False):
        raw = self.call("get", "namespace", NAMESPACE, "--ignore-not-found", "-o", "json", namespaced=False)
        if not raw.strip():
            if allow_missing:
                return
            raise ValueError("Workshop namespace does not exist")
        labels = json.loads(raw).get("metadata", {}).get("labels", {})
        if any(labels.get(key) != value for key, value in OWNER.items()):
            raise ValueError("Refusing to mutate namespace without workshop ownership label")

    def rollout(self, service):
        self.call("rollout", "status", "deployment/" + service + "-api", "--timeout=300s")


def apply(config, state):
    manifests = render(config, state)
    cluster = Cluster(required(state["aks"], "clusterName"),
                      config.get("deployment", {}).get("protectedClusterNames", []))
    cluster.guard_namespace(allow_missing=True)
    cluster.call("apply", "-f", "-", payload=json.dumps(manifests))
    for service in ("catalog", "inventory"):
        cluster.rollout(service)
    cluster.call("wait", "--for=condition=Programmed", "gateway/" + GATEWAY, "--timeout=300s")
    service = json.loads(cluster.call("get", "service", GATEWAY + "-approuting-istio", "-o", "json"))
    expected_ip, sources, annotations = gateway_settings(config, state)
    addresses = [item.get("ip") for item in service.get("status", {}).get("loadBalancer", {}).get("ingress", [])]
    if addresses != [expected_ip]:
        raise RuntimeError("Gateway must expose only the configured IPv4 address")
    spec = service["spec"]
    if (any(service["metadata"].get("annotations", {}).get(key) != value for key, value in annotations.items())
            or spec.get("loadBalancerSourceRanges") != sources
            or spec.get("externalTrafficPolicy") != "Local"):
        raise RuntimeError("Managed gateway did not preserve the APIM-only load balancer settings")
    ports = {p["port"] for p in spec["ports"]}
    if 80 not in ports or ports - {80, 15021}:
        raise RuntimeError("Gateway has unexpected listener ports")
    route = json.loads(cluster.call("get", "httproute", "inventory", "-o", "json"))
    conditions = [c for parent in route.get("status", {}).get("parents", []) for c in parent.get("conditions", [])]
    if not all(any(c["type"] == typ and c["status"] == "True" for c in conditions)
               for typ in ("Accepted", "ResolvedRefs")):
        raise RuntimeError("Inventory HTTPRoute is not accepted/resolved")
    return {"namespace": NAMESPACE, "gatewayIp": expected_ip, "gatewayUrl": "http://" + expected_ip}


def bootstrap(config, state):
    sql = state["sql"]
    server = required(sql, "sqlServerFqdn")
    if not re.fullmatch(r"[a-z0-9-]+\.database\.windows\.net", server):
        raise ValueError("Expected Azure SQL server FQDN")
    client_ids = [str(uuid.UUID(required(sql, service + "IdentityClientId"))) for service in ("catalog", "inventory")]
    databases = [required(sql, service + "DatabaseName") for service in ("catalog", "inventory")]
    if len(set(client_ids)) != 2 or len(set(databases)) != 2:
        raise ValueError("Services require separate identities and databases")
    if os.getenv("AZURE_FEDERATED_TOKEN_FILE"):
        raise ValueError("Bootstrap requires local privileged Entra credentials")
    for service in ("catalog", "inventory"):
        env = dict(os.environ)
        for key in ("DATABASE_URL", "APPLICATIONINSIGHTS_CONNECTION_STRING", "AZURE_CLIENT_ID"):
            env.pop(key, None)
        env.update({"SQL_SERVER": server, "SQL_DATABASE": required(sql, service + "DatabaseName"),
                    "PYTHONPATH": os.pathsep.join([str(ROOT / "services"), str(ROOT / "services" / service)])})
        run([sys.executable, "-m", "shared.bootstrap", "--service", service,
             "--client-id", required(sql, service + "IdentityClientId")], env=env, timeout=180)
    return {"bootstrapped": ["catalog", "inventory"], "permissions": "object-scoped DML; no runtime DDL"}


def fault(state, service, error_rate, latency_ms, protected_clusters=()):
    cluster = Cluster(required(state["aks"], "clusterName"), protected_clusters)
    cluster.guard_namespace()
    cluster.call("set", "env", "deployment/" + service + "-api",
                 f"FAULT_ERROR_RATE={error_rate}", f"FAULT_LATENCY_MS={latency_ms}")
    cluster.rollout(service)
    return {"service": service, "errorRate": error_rate, "latencyMs": latency_ms}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("HTTP redirects are not allowed")


def request(url, path, payload=None, timeout=30):
    headers = {"Accept": "application/json"}
    body = None
    if payload is not None:
        headers["Content-Type"] = "application/json"
        body = json.dumps(payload).encode()
    req = urllib.request.Request(url.rstrip("/") + path, data=body, headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect()).open(req, timeout=timeout) as response:
            return response.status, json.load(response)
    except urllib.error.HTTPError as error:
        return error.code, {}


def check_url(url):
    parsed = urllib.parse.urlsplit(url)
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ValueError("URL must have a host and no credentials, query or fragment")
    if parsed.scheme == "https":
        return url.rstrip("/")
    if parsed.scheme == "http":
        try:
            address = ipaddress.ip_address(parsed.hostname)
            if address.is_loopback or private_ip(str(address)):
                return url.rstrip("/")
        except ValueError:
            pass
    raise ValueError("Use HTTPS, or HTTP to a private/loopback IP for lab validation")


def smoke(url):
    # Probes are deliberately absent from the public OpenAPI/APIM contract.
    for path in ("/stock", "/stock/SKU-1001"):
        status, _ = request(url, path)
        if status != 200:
            raise RuntimeError(f"Smoke GET {path} returned {status}, expected 200")
    path = "/stock/SKU-1001/adjustments"
    status, received = request(url, path, {"delta": 1, "reason": "runtime smoke receive"})
    if status != 201 or received.get("delta") != 1:
        raise RuntimeError(f"Smoke adjustment returned {status}, expected 201")
    status, issued = request(url, path, {"delta": -1, "reason": "runtime smoke restore"})
    if status != 201 or issued.get("on_hand_after") != received["on_hand_after"] - 1:
        raise RuntimeError("Smoke compensating adjustment failed; check SKU-1001 stock")
    return {"smoke": "passed", "stockRestored": True}


def traffic(url, count, interval, duration=0):
    if not 0 <= duration <= 3600 or (duration and not 5 <= interval <= 60):
        raise ValueError("duration must be 0..3600 seconds; timed traffic requires interval 5..60")
    statuses = {}
    deadline = time.monotonic() + duration if duration else None
    iterations = 0
    while (deadline is None and iterations < count) or (deadline is not None and time.monotonic() < deadline):
        status, _ = request(url, "/stock/SKU-1001")
        statuses[str(status)] = statuses.get(str(status), 0) + 1
        path = "/stock/SKU-1001/adjustments"
        status, _ = request(url, path, {"delta": 1, "reason": "runtime traffic receive"})
        key = "adjustment:" + str(status)
        statuses[key] = statuses.get(key, 0) + 1
        if status == 201:
            restored, _ = request(url, path, {"delta": -1, "reason": "runtime traffic restore"})
            key = "adjustment:" + str(restored)
            statuses[key] = statuses.get(key, 0) + 1
            if restored != 201:
                raise RuntimeError("Traffic compensating adjustment failed; stop faults and check SKU-1001 stock")
        iterations += 1
        if deadline is not None:
            time.sleep(min(interval, max(0, deadline - time.monotonic())))
        elif iterations < count:
            time.sleep(interval)
    return {"iterations": iterations, "statuses": statuses}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["render", "apply", "bootstrap", "smoke", "traffic", "fault", "reset"])
    parser.add_argument("--config", required=True, type=Path)
    parser.add_argument("--state", required=True, type=Path)
    parser.add_argument("--execute", action="store_true", help="Explicitly permit external operations")
    parser.add_argument("--url", help="Inventory base URL; otherwise config.runtime.url")
    parser.add_argument("--service", choices=["catalog", "inventory"], default="catalog")
    parser.add_argument("--error-rate", type=float, default=1.0)
    parser.add_argument("--latency-ms", type=int, default=0)
    parser.add_argument("--count", type=int, default=30)
    parser.add_argument("--interval", type=float, default=1.0)
    parser.add_argument("--duration", type=int, default=0)
    args = parser.parse_args(argv)
    try:
        config = json.loads(args.config.read_text())
        state = json.loads(args.state.read_text())
        protected_clusters = config.get("deployment", {}).get("protectedClusterNames", [])
        if config.get("runtime", {}).get("namespace", NAMESPACE) != NAMESPACE:
            raise ValueError("Only the dedicated inventory namespace is supported")
        if not 0 <= args.error_rate <= 1 or not 0 <= args.latency_ms <= 30000:
            raise ValueError("error-rate must be 0..1 and latency-ms 0..30000")
        if not 1 <= args.count <= 1000 or not 0 <= args.interval <= 60:
            raise ValueError("count must be 1..1000 and interval 0..60 seconds")
        if not 0 <= args.duration <= 3600 or (args.duration and not 5 <= args.interval <= 60):
            raise ValueError("duration must be 0..3600 seconds; timed traffic requires interval 5..60")
        if args.command in {"render", "apply"}:
            manifests = render(config, state)
            result = apply(config, state) if args.command == "apply" and args.execute else manifests
        elif not args.execute:
            result = {"command": args.command, "executed": False, "hint": "Pass --execute to run external operations"}
        elif args.command == "bootstrap":
            result = bootstrap(config, state)
        elif args.command == "fault":
            result = fault(state, args.service, args.error_rate, args.latency_ms, protected_clusters)
        elif args.command == "reset":
            result = {"reset": [fault(state, service, 0, 0, protected_clusters)
                                for service in ("catalog", "inventory")]}
        else:
            url = check_url(args.url or required(config.get("runtime", {}), "url"))
            result = smoke(url) if args.command == "smoke" else traffic(url, args.count, args.interval, args.duration)
        print(json.dumps(result, indent=2))
        return 0
    except (ValueError, KeyError, OSError, RuntimeError, subprocess.TimeoutExpired) as error:
        print(f"runtime: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
