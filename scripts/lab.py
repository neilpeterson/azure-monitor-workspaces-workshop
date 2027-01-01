#!/usr/bin/env python3
"""Explicit, isolated workshop deployment. Never selects the CLI default subscription."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]
COMPONENTS = ("monitoring", "network", "acr", "aks", "sql", "afd", "apim", "sre-agent", "health-model")
DEPENDENCIES = {
    "monitoring": (),
    "network": ("monitoring",),
    "acr": ("network", "monitoring"),
    "aks": ("network", "acr", "monitoring"),
    "sql": ("network", "aks", "monitoring"),
    "afd": ("monitoring",),
    "apim": ("network", "afd", "monitoring"),
    "sre-agent": (),
    "health-model": ("monitoring", "aks", "sql", "afd", "apim"),
}
OWNER_TAG = "aks-health-model-lab"
PROVIDERS = {
    "monitoring": {"Microsoft.Insights", "Microsoft.OperationalInsights"},
    "network": {"Microsoft.Network", "Microsoft.Insights"},
    "acr": {"Microsoft.ContainerRegistry", "Microsoft.Network", "Microsoft.Authorization"},
    "aks": {"Microsoft.ContainerService", "Microsoft.ManagedIdentity", "Microsoft.Insights", "Microsoft.Authorization", "Microsoft.Network"},
    "sql": {"Microsoft.Sql", "Microsoft.Network", "Microsoft.ManagedIdentity"},
    "afd": {"Microsoft.Cdn", "Microsoft.Network", "Microsoft.Insights"},
    "apim": {"Microsoft.ApiManagement", "Microsoft.Authorization"},
    "sre-agent": {"Microsoft.App", "Microsoft.ManagedIdentity", "Microsoft.Authorization"},
    "health-model": {"Microsoft.CloudHealth", "Microsoft.Insights", "Microsoft.Authorization"},
}


class LabError(Exception):
    pass


def run(args, *, timeout=7200, env=None, input_text=None):
    try:
        result = subprocess.run(
            [str(a) for a in args], cwd=ROOT, text=True, capture_output=True,
            check=False, timeout=timeout, env=env, input=input_text,
        )
    except FileNotFoundError as exc:
        raise LabError(f"Missing tool: {args[0]}") from exc
    except subprocess.TimeoutExpired as exc:
        raise LabError(f"{args[0]} timed out after {timeout}s; inspect deployment before retrying") from exc
    if result.returncode:
        raise LabError(f"{args[0]} failed ({result.returncode}): {result.stderr.strip()}")
    return result.stdout


def az(*args):
    return run(["az", *args, "--only-show-errors"])


def az_json(*args):
    try:
        return json.loads(az(*args, "--output", "json"))
    except json.JSONDecodeError as exc:
        raise LabError("Azure CLI returned invalid JSON") from exc


def require_version(value, minimum, label):
    match = re.search(r"(\d+)\.(\d+)\.(\d+)", value)
    if not match or tuple(map(int, match.groups())) < minimum:
        raise LabError(f"{label} must be at least {'.'.join(map(str, minimum))}")


def bicep_preflight():
    require_version(az("bicep", "version"), (0, 44, 1), "Bicep")
    require_version(az_json("version")["azure-cli"], (2, 86, 0), "Azure CLI")


def load_config(path):
    path = Path(path).expanduser().resolve()
    if not path.is_file() or path.suffix != ".bicepparam":
        raise LabError(f"Parameter file not found: {path}. Copy the documented lab example first.")
    compiled = json.loads(az("bicep", "build-params", "--file", path, "--stdout"))
    document = compiled.get("parametersJson", compiled)
    if isinstance(document, str):
        document = json.loads(document)
    try:
        return document["parameters"]["config"]["value"]
    except (KeyError, TypeError) as exc:
        raise LabError("Parameter file must resolve to a config object") from exc


def value_at(config, path):
    value = config
    try:
        for key in path.split("."):
            value = value[key]
    except (KeyError, TypeError) as exc:
        raise LabError(f"Missing configuration: {path}") from exc
    if value is None or value == "" or (isinstance(value, str) and ("<" in value or ">" in value)):
        raise LabError(f"Set {path}; unresolved placeholders cannot be deployed")
    return value


def validate_config(config, component="all"):
    private_networking = config.get("network", {}).get("privateNetworkingEnabled", True)
    if type(private_networking) is not bool:
        raise LabError("network.privateNetworkingEnabled must be a boolean")
    if not private_networking and config.get("apim", {}).get("skuName", "Developer") != "Developer":
        raise LabError("Public networking requires APIM Developer for a dedicated outbound IP")
    fields = [
        "deployment.subscriptionId", "deployment.tenantId", "deployment.location",
        "deployment.resourceGroupName", "deployment.namePrefix",
        "deployment.environmentName", "tags.owner",
    ]
    selected = set(COMPONENTS if component == "all" else (component,))
    if selected & {"network", "acr", "aks", "sql"}:
        fields.append("developerAccess.publicIpv4Cidr")
    if "sql" in selected:
        fields += ["sqlAdmin.displayName", "sqlAdmin.objectId", "sqlAdmin.principalType"]
    if "aks" in selected:
        fields += ["aks.adminGroupObjectIds", "aks.kubernetesVersion"]
    if "acr" in selected:
        fields.append("developerAccess.principalObjectId")
    if "apim" in selected:
        fields += ["apim.publisherName", "apim.publisherEmail"]
    if "sre-agent" in selected:
        fields += ["sreAgent.name", "sreAgent.location", "sreAgent.operatorObjectId", "sreAgent.modelProvider"]
    if "health-model" in selected:
        fields.append("healthModel.location")
        health_settings(config)
    for field in fields:
        value_at(config, field)
    for field in ("developerAccess.principalObjectId", "sqlAdmin.objectId", "sreAgent.operatorObjectId"):
        if field in fields:
            try:
                uuid.UUID(value_at(config, field))
            except (ValueError, TypeError) as exc:
                raise LabError(f"{field} must be an Entra object UUID") from exc
    deployment = config["deployment"]
    for name in ("subscriptionId", "tenantId"):
        try:
            uuid.UUID(deployment[name])
        except (ValueError, TypeError) as exc:
            raise LabError(f"deployment.{name} must be a UUID") from exc
    for key in ("protectedResourceGroupNames", "protectedClusterNames"):
        names = deployment.get(key, [])
        if not isinstance(names, list) or any(
                not isinstance(name, str) or not name.strip() or "<" in name or ">" in name
                for name in names):
            raise LabError(f"deployment.{key} must be a list of resolved resource names")
    protected_groups = {name.casefold() for name in deployment.get("protectedResourceGroupNames", [])}
    if deployment["resourceGroupName"].casefold() in protected_groups:
        raise LabError("Refusing to target an existing shared reference resource group")
    if not re.fullmatch(r"[a-z][a-z0-9-]{2,20}", deployment["namePrefix"]):
        raise LabError("namePrefix must be 3-21 lowercase letters/digits/hyphens, starting with a letter")
    if selected & {"network", "aks"}:
        network = config.get("network", {})
        tag = network.get("publicIpTag", "")
        if not isinstance(tag, str) or (tag and (tag != tag.strip() or "<" in tag or ">" in tag)):
            raise LabError("network.publicIpTag must be empty or a resolved IP allocation tag")
        if tag:
            locations = network.get("publicIpTagAllowedLocations", [])
            if not isinstance(locations, list) or not locations or any(
                    not isinstance(location, str) or not re.fullmatch(r"[a-z0-9]+", location)
                    for location in locations):
                raise LabError("network.publicIpTagAllowedLocations must list approved Azure region names")
            if deployment["location"].lower().replace(" ", "") not in locations:
                raise LabError(
                    "Tagged public IPs must share the VNet/NAT/AKS region; "
                    "deployment.location must be in network.publicIpTagAllowedLocations"
                )
    if "developerAccess.publicIpv4Cidr" in fields:
        try:
            cidr = ipaddress.ip_network(config["developerAccess"]["publicIpv4Cidr"], strict=True)
        except ValueError as exc:
            raise LabError("Developer access requires a single explicit public IPv4 /32") from exc
        if cidr.version != 4 or cidr.prefixlen != 32 or not cidr.network_address.is_global:
            raise LabError("Developer access requires a single explicit public IPv4 /32")
    if "aks" in selected:
        groups = config["aks"]["adminGroupObjectIds"]
        if not isinstance(groups, list) or len(groups) != 1:
            raise LabError("aks.adminGroupObjectIds must contain exactly one lab administrator Entra group")
        for group in groups:
            try:
                uuid.UUID(group)
            except (ValueError, TypeError) as exc:
                raise LabError("AKS admin group IDs must be UUIDs") from exc
    if "apim" in selected and config["apim"].get("backendTransport") != "http":
        raise LabError("This lab implements HTTP to AKS; HTTPS remains an explicit follow-up")
    if selected & {"network", "afd", "apim"}:
        if config.get("apim", {}).get("skuName", "Developer") not in ("Developer", "PremiumV2"):
            raise LabError("apim.skuName must be Developer or PremiumV2")
    if "network" in selected and private_networking:
        try:
            network = config["network"]
            vnet = ipaddress.ip_network(network["vnetAddressPrefix"])
            subnets = [ipaddress.ip_network(network[key]) for key in
                       ("aksSubnetPrefix", "apimSubnetPrefix", "privateEndpointSubnetPrefix", "buildSubnetPrefix")]
            if config.get("apim", {}).get("skuName") == "PremiumV2" and subnets[1].prefixlen > 27:
                raise ValueError("PremiumV2 requires an APIM subnet of /27 or larger")
            for index, subnet in enumerate(subnets):
                if not subnet.subnet_of(vnet) or any(subnet.overlaps(other) for other in subnets[index + 1:]):
                    raise ValueError("subnets must be disjoint and inside the VNet")
            ingress = ipaddress.ip_address(network["ingressIpAddress"])
            if ingress not in subnets[0] or int(ingress) - int(subnets[0].network_address) < 4 or ingress == subnets[0].broadcast_address:
                raise ValueError("ingress must be a usable address in the AKS subnet")
            service = ipaddress.ip_network(network["serviceCidr"])
            pods = ipaddress.ip_network(network["podCidr"])
            if service.overlaps(vnet) or pods.overlaps(vnet) or service.overlaps(pods):
                raise ValueError("service, pod, and VNet CIDRs must not overlap")
        except (KeyError, ValueError, TypeError) as exc:
            raise LabError(f"Invalid network configuration: {exc}") from exc
    return deployment


def check_account(config):
    deployment = config["deployment"]
    account = az_json("account", "show", "--subscription", deployment["subscriptionId"])
    if account["tenantId"].lower() != deployment["tenantId"].lower():
        raise LabError("Selected subscription belongs to a different tenant")
    if account.get("state") != "Enabled":
        raise LabError("Selected subscription is not enabled")


def check_providers(config, component):
    selected = COMPONENTS if component == "all" else (component,)
    namespaces = set().union(*(PROVIDERS.get(name, set()) for name in selected))
    for namespace in sorted(namespaces):
        provider = az_json("provider", "show", "--namespace", namespace,
                           "--subscription", config["deployment"]["subscriptionId"])
        if provider.get("registrationState") != "Registered":
            raise LabError(f"Register {namespace} in the selected subscription before deployment")
        if namespace == "Microsoft.CloudHealth":
            model_type = next((item for item in provider.get("resourceTypes", [])
                               if item["resourceType"].lower() == "healthmodels"), {})
            location = config["healthModel"]["location"].lower().replace(" ", "")
            if location not in [item.lower().replace(" ", "") for item in model_type.get("locations", [])]:
                raise LabError("healthModel.location is not advertised by Microsoft.CloudHealth")
            if "2026-11-01" not in model_type.get("apiVersions", []):
                raise LabError("Microsoft.CloudHealth does not advertise the required 2026-11-01 API")


def health_settings(config):
    defaults = json.loads((ROOT / "infra/health-model/settings.json").read_text())
    overrides = config.get("healthModel", {}).get("settings", {})
    if not isinstance(overrides, dict) or set(overrides) - set(defaults):
        raise LabError("Unknown healthModel.settings; use the documented signal settings")
    settings = {**defaults, **overrides}
    for key in ("errorDegradedPercent", "errorUnhealthyPercent", "latencyDegradedMs",
                "latencyUnhealthyMs", "windowMinutes", "ingestionDelayMinutes",
                "refreshMinutes", "minimumSamples"):
        if type(settings[key]) is not int or settings[key] < 0:
            raise LabError(f"healthModel.settings.{key} must be a nonnegative integer")
    if not 0 < settings["errorDegradedPercent"] < settings["errorUnhealthyPercent"] <= 100:
        raise LabError("Health error thresholds must satisfy 0 < degraded < unhealthy <= 100")
    if not 0 < settings["latencyDegradedMs"] < settings["latencyUnhealthyMs"] <= 60000:
        raise LabError("Health latency thresholds must satisfy 0 < degraded < unhealthy <= 60000")
    if (settings["windowMinutes"] not in (5, 15, 30, 60)
            or settings["refreshMinutes"] not in (1, 5, 10, 15, 30, 60)
            or settings["ingestionDelayMinutes"] > 15
            or not 1 <= settings["minimumSamples"] <= 1000):
        raise LabError("Invalid health window, refresh interval, ingestion delay, or sample minimum")
    locations = settings["syntheticLocations"]
    if (type(settings["syntheticReadEnabled"]) is not bool
            or not isinstance(locations, list) or not 1 <= len(locations) <= 16
            or len(set(map(str, locations))) != len(locations)
            or any(not isinstance(item, str) or not re.fullmatch(r"[a-z0-9-]+", item) for item in locations)):
        raise LabError("Synthetic settings require a boolean and 1..16 unique Azure test-location IDs")
    return settings


def health_model_id(config):
    deployment = config["deployment"]
    return (f"/subscriptions/{deployment['subscriptionId']}/resourceGroups/{deployment['resourceGroupName']}"
            f"/providers/Microsoft.CloudHealth/healthmodels/health-{deployment['namePrefix']}")


def health_report(config, *, expected_state=None):
    settings = health_settings(config)
    url = f"https://management.azure.com{health_model_id(config)}/entities?api-version=2026-11-01"
    entities = []
    while url:
        response = az_json("rest", "--method", "get", "--url", url)
        entities.extend(response.get("value", []))
        url = response.get("nextLink")
        if url and not url.startswith(f"https://management.azure.com{health_model_id(config)}/entities?"):
            raise LabError("Unexpected health-model pagination URL")
    graph = json.loads((ROOT / "infra/health-model/model.json").read_text())
    root_name = f"health-{config['deployment']['namePrefix']}"
    expected_names = {root_name, *(item["name"] for item in graph["entities"])}
    issues = []
    if {item["name"] for item in entities} != expected_names:
        issues.append("Expected model entities are missing or unexpected entities are present")
    now = datetime.now(timezone.utc)
    max_age = (settings["refreshMinutes"] * 2 + settings["ingestionDelayMinutes"] + 5) * 60
    report = []
    count = 0
    for entity in entities:
        props = entity.get("properties", {})
        name = entity["name"]
        if props.get("provisioningState") != "Succeeded":
            issues.append(f"{name}: provisioning is not Succeeded")
        for group in (props.get("signalGroups") or {}).values():
            if not group:
                continue
            signals = list(group.get("signals") or [])
            resource_health = group.get("resourceHealth") or {}
            if resource_health.get("enabled") == "Enabled":
                signals.append({**resource_health, "name": "resource-health"})
            for signal in signals:
                count += 1
                label = f"{name}/{signal['name']}"
                status = signal.get("status") or {}
                if status.get("healthState") not in ("Healthy", "Degraded", "Unhealthy"):
                    issues.append(f"{label}: missing/Unknown evaluation; check telemetry and model RBAC")
                if signal["name"] != "resource-health":
                    try:
                        reported = datetime.fromisoformat((status.get("reportedAt") or "").replace("Z", "+00:00"))
                        age = (now - reported).total_seconds()
                        if not -60 <= age <= max_age:
                            issues.append(f"{label}: stale evaluation")
                    except (TypeError, ValueError):
                        issues.append(f"{label}: no valid evaluation timestamp")
                if "coverage" in signal["name"] and status.get("value") != 0:
                    issues.append(f"{label}: insufficient traffic or synthetic results")
        report.append({"entity": name, "state": props.get("healthState", "Unknown")})
    expected_count = 26 if settings["syntheticReadEnabled"] else 24
    if count != expected_count:
        issues.append(f"Expected {expected_count} signals, observed {count}")
    root = next((item["state"] for item in report if item["entity"] == root_name), "Unknown")
    if expected_state and root != expected_state:
        issues.append(f"Root state is {root}; expected {expected_state}")
    print(json.dumps({"entities": report, "evaluationIssues": issues}, indent=2))
    if not expected_state and issues:
        print("health-model: evaluation pending; sustain traffic and run make health-check after ingestion")
    if expected_state and issues:
        raise LabError("Health validation incomplete; sustain traffic, allow ingestion/RBAC propagation, then retry make health-check")


def annotate_health(config, event, entity=None):
    # An annotation failure must not make a successful rollout/fault reset look failed.
    try:
        model_id = health_model_id(config)
        models = az_json("resource", "list", *scope(config),
                         "--resource-type", "Microsoft.CloudHealth/healthmodels")
        if not any(item["id"].lower() == model_id.lower() for item in models):
            return
        name = entity or f"health-{config['deployment']['namePrefix']}"
        az("rest", "--method", "post",
           "--url", f"https://management.azure.com{model_id}/entities/{name}/addDataAnnotation?api-version=2026-11-01",
           "--body", json.dumps({"annotationDetails": {"event": event}, "description": event}))
    except LabError as exc:
        print(f"WARNING: operation succeeded, but health annotation failed: {exc}", file=sys.stderr)


def scope(config):
    deployment = config["deployment"]
    return ["--subscription", deployment["subscriptionId"], "--resource-group", deployment["resourceGroupName"]]


def expected_tags(config):
    return {**config["tags"], "workshop": OWNER_TAG, "environment": config["deployment"]["environmentName"],
            "networking": "private" if config.get("network", {}).get("privateNetworkingEnabled", True) else "public"}


def check_group(config, *, create=False):
    deployment = config["deployment"]
    args = ["--subscription", deployment["subscriptionId"], "--name", deployment["resourceGroupName"]]
    exists = az_json("group", "exists", *args)
    if not exists:
        if not create:
            raise LabError("Workshop resource group does not exist; deploy it first")
        tags = [f"{key}={value}" for key, value in expected_tags(config).items()]
        return az_json("group", "create", *args, "--location", deployment["location"], "--tags", *tags)
    group = az_json("group", "show", *args)
    tags = group.get("tags") or {}
    if tags.get("workshop") != OWNER_TAG or tags.get("environment") != deployment["environmentName"]:
        raise LabError("Resource group is not owned by this workshop/environment; refusing to modify it")
    if tags.get("networking", "private") != expected_tags(config)["networking"]:
        raise LabError("Changing networking mode requires a new resource group; in-place conversion is not supported")
    return group


def deployment_name(component):
    return f"workshop-{component}"


def outputs(config, component):
    try:
        result = az_json("deployment", "group", "show", *scope(config), "--name", deployment_name(component))
    except LabError as exc:
        raise LabError(f"Missing/unreadable {component} deployment; deploy-{component} first") from exc
    properties = result.get("properties", {})
    if properties.get("provisioningState") != "Succeeded":
        raise LabError(f"{component} deployment is not Succeeded; inspect it before continuing")
    values = {key: item["value"] for key, item in (properties.get("outputs") or {}).items()}
    # Wrappers expose a single object so module contracts remain decoupled.
    return values.get("result", values)


def dependencies(config, component):
    names = DEPENDENCIES[component]
    if component == "apim" and not config.get("network", {}).get("privateNetworkingEnabled", True):
        names += ("aks",)
    return {name: outputs(config, name) for name in names}


def write_private(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as handle:
        handle.write(text)
    os.chmod(path, 0o600)


def parameter_binding(params, component):
    folder = ROOT / "infra/parameters/.generated"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{component}.bicepparam"
    template = ROOT / "infra/deployments" / f"{component}.bicep"
    if not template.is_file():
        raise LabError(f"No deployable template for {component}")
    source = os.path.relpath(Path(params).resolve(), folder)
    if any(char in source for char in ("'", "\n", "\r", "\\")):
        raise LabError("Parameter file path contains unsupported Bicep string characters")
    write_private(target, f"using '../../deployments/{component}.bicep'\nextends '{source}'\n")
    return target


def apim_public_access_disabled(config, deps):
    for component in ("network", "afd"):
        if deps[component].get("apimSkuName", "Developer") != "PremiumV2":
            raise LabError(f"Deploy {component} with PremiumV2 parameters before APIM")
    expected_id = deps["afd"]["apimResourceId"].casefold()
    services = az_json("apim", "list", *scope(config))
    service = next((item for item in services if item["id"].casefold() == expected_id), None)
    if service is None:
        return False
    if service["sku"]["name"] != "PremiumV2" or service.get("virtualNetworkType") != "Internal":
        raise LabError("PremiumV2 internal injection requires a fresh APIM instance; no in-place conversion is supported")
    return service.get("publicNetworkAccess") == "Disabled"


def complete_private_link(config, apim, afd, *, attempts=360, interval=10):
    """Approve only this origin's uniquely marked request, then close public access."""
    group_prefix = (
        f"/subscriptions/{config['deployment']['subscriptionId']}/resourceGroups/"
        f"{config['deployment']['resourceGroupName']}/providers/"
    ).casefold()
    apim_id = apim["resourceId"]
    profile_id = afd["profileResourceId"]
    if (apim_id.casefold() != afd["apimResourceId"].casefold()
            or not apim_id.casefold().startswith(group_prefix + "microsoft.apimanagement/service/")
            or not profile_id.casefold().startswith(group_prefix + "microsoft.cdn/profiles/")):
        raise LabError("Private Link resources must belong to this lab's APIM and Front Door")
    message = f"workshop-afd:{afd['frontDoorId']}"
    if apim["privateLinkRequestMessage"] != message:
        raise LabError("Private Link request marker does not match the lab's Front Door")
    service_url = f"https://management.azure.com{apim_id}?api-version=2024-05-01"
    origin_url = (
        f"https://management.azure.com{profile_id}/originGroups/apim/origins/apim"
        "?api-version=2024-09-01"
    )
    connections_url = (
        f"https://management.azure.com{apim_id}/privateEndpointConnections?api-version=2024-05-01"
    )
    print("apim: waiting for Front Door Private Link approval")
    submitted = set()
    for attempt in range(attempts):
        origin = az_json("rest", "--method", "get", "--url", origin_url)
        link = origin.get("properties", {}).get("sharedPrivateLinkResource", {})
        if (link.get("privateLink", {}).get("id", "").casefold() != apim_id.casefold()
                or link.get("groupId") != "Gateway" or link.get("requestMessage") != message):
            raise LabError("Front Door origin does not match the expected private APIM connection")
        if link.get("status") == "Approved":
            break
        if link.get("status") in ("Rejected", "Disconnected", "Timeout"):
            raise LabError("Front Door Private Link was rejected/disconnected; inspect it before retrying")
        connections = az_json("rest", "--method", "get", "--url", connections_url)
        candidates = [
            item for item in connections.get("value", [])
            if item.get("properties", {}).get("privateLinkServiceConnectionState", {}).get("description") == message
        ]
        if len(candidates) > 1 or connections.get("nextLink"):
            raise LabError("Ambiguous private endpoint requests; refusing automatic approval")
        if candidates:
            connection = candidates[0]
            connection_id = connection["id"]
            prefix = f"{apim_id}/privateEndpointConnections/".casefold()
            if (not connection_id.casefold().startswith(prefix)
                    or "/" in connection_id[len(prefix):] or not connection_id[len(prefix):]):
                raise LabError("Private endpoint connection is outside the expected APIM resource")
            provisioning = connection["properties"].get("provisioningState")
            if provisioning == "Failed":
                raise LabError("APIM private endpoint provisioning failed; inspect it before retrying")
            state = connection["properties"]["privateLinkServiceConnectionState"]["status"]
            if state == "Pending":
                if connection_id not in submitted:
                    az("rest", "--method", "put", "--url",
                       f"https://management.azure.com{connection_id}?api-version=2024-05-01",
                       "--body", json.dumps({"id": connection_id, "properties": {"privateLinkServiceConnectionState": {
                           "status": "Approved", "description": message,
                       }}}))
                    submitted.add(connection_id)
            elif state != "Approved":
                raise LabError("APIM private endpoint is not pending/approved; inspect it before retrying")
            elif link.get("status") is None and provisioning == "Succeeded":
                # Some AFD responses omit status; the matched APIM connection is authoritative.
                break
        if attempt + 1 < attempts:
            time.sleep(interval)
    else:
        raise LabError("Timed out waiting for the lab's Front Door Private Link; retry make deploy apim after inspection")

    service = az_json("rest", "--method", "get", "--url", service_url)
    if service.get("sku", {}).get("name") != "PremiumV2" or service["properties"].get("virtualNetworkType") != "Internal":
        raise LabError("Refusing public-access changes on an APIM instance without PremiumV2 internal injection")
    if service["properties"].get("publicNetworkAccess") != "Disabled":
        az("rest", "--method", "patch", "--url", service_url,
           "--body", json.dumps({"properties": {"publicNetworkAccess": "Disabled"}}))
    for attempt in range(attempts):
        service = az_json("rest", "--method", "get", "--url", service_url)
        properties = service["properties"]
        if properties.get("provisioningState") == "Failed":
            raise LabError("APIM failed while disabling public access")
        if properties.get("publicNetworkAccess") == "Disabled" and properties.get("provisioningState") == "Succeeded":
            print("apim: Front Door Private Link approved; public network access disabled")
            return
        if attempt + 1 < attempts:
            time.sleep(interval)
    raise LabError("Timed out verifying APIM public network access is disabled")


def deploy_component(config, params, component, *, what_if=False):
    validate_config(config, "all" if component == "main" else component)
    deps = {} if component == "main" else dependencies(config, component)
    private_networking = config.get("network", {}).get("privateNetworkingEnabled", True)
    if "network" in deps and deps["network"].get("privateNetworkingEnabled", True) != private_networking:
        raise LabError("Networking mode differs from the deployed network; use a new resource group")
    if not private_networking and component in ("sql", "apim"):
        key = "outboundIpAddress" if component == "sql" else "gatewayPublicIpAddress"
        try:
            if not ipaddress.IPv4Address(deps["aks"][key]).is_global:
                raise ValueError("not a public IPv4 address")
        except (KeyError, ValueError, TypeError) as exc:
            raise LabError(f"Public {component} requires a valid AKS {key}; deploy AKS first") from exc
    binding = parameter_binding(params, component)
    # Type-check the final inherited parameter assignments before any deployment.
    compiled = az_json("bicep", "build-params", "--file", binding, "--stdout")
    command = "what-if" if what_if else "create"
    with tempfile.TemporaryDirectory(prefix="workshop-") as temporary:
        template_path = Path(temporary) / "template.json"
        parameter_path = Path(temporary) / "parameters.json"
        parameters = json.loads(compiled["parametersJson"])
        assignments = parameters["parameters"]
        assignments["dependencies"] = {"value": deps}
        if component == "health-model":
            assignments["enableHealthModel"] = {"value": True}
        if component == "apim" and private_networking and config["apim"].get("skuName") == "PremiumV2":
            assignments["disablePublicNetworkAccess"] = {"value": apim_public_access_disabled(config, deps)}
        write_private(template_path, compiled["templateJson"])
        write_private(parameter_path, json.dumps(parameters))
        result = az(
            "deployment", "group", command, *scope(config), "--name", deployment_name(component),
            "--template-file", template_path, "--parameters", f"@{parameter_path}", "--mode", "Incremental",
        )
    if what_if:
        print(result)
    else:
        if component == "apim" and private_networking and config["apim"].get("skuName") == "PremiumV2":
            complete_private_link(config, outputs(config, "apim"), deps["afd"])
        if component == "acr":
            registry = outputs(config, "acr")
            if registry.get("buildAgentPoolName"):
                az("acr", "agentpool", "update", "--registry", registry["registryName"],
                   "--name", registry["buildAgentPoolName"], "--count", "0",
                   "--subscription", config["deployment"]["subscriptionId"])
        if component == "health-model":
            health_report(config)
            annotate_health(config, "Health model deployment completed")
        print(f"{component}: deployment completed")


def local_check():
    bicep_preflight()
    templates = sorted((ROOT / "infra").rglob("*.bicep"))
    if not templates:
        raise LabError("No infrastructure templates found")
    for path in templates:
        az("bicep", "build", "--file", path, "--stdout")
    for component in DEPENDENCIES:
        if (ROOT / "infra/deployments" / f"{component}.bicep").exists():
            binding = parameter_binding(ROOT / "infra/parameters/base.bicepparam", component)
            az("bicep", "build-params", "--file", binding, "--stdout")
    if (ROOT / "infra/deployments/main.bicep").exists():
        for example in ("base.bicepparam", "public.example.bicepparam"):
            binding = parameter_binding(ROOT / "infra/parameters" / example, "main")
            az("bicep", "build-params", "--file", binding, "--stdout")
    run_tests()
    run(["git", "diff", "--check"], timeout=30)
    print("Bicep templates/parameter bindings, services, and deployment/runtime tests passed.")


def run_tests():
    if sys.version_info < (3, 10):
        raise LabError("Use Python 3.12+ with the documented service/dev requirements; set PYTHON or activate .venv")
    for paths in (["services/catalog/tests"], ["services/inventory/tests"], ["tests", "services/test_smoke.py"]):
        print(run([sys.executable, "-m", "pytest", *paths, "-q"], timeout=300).strip())


def require_tools(*tools):
    missing = [tool for tool in tools if shutil.which(tool) is None]
    if missing:
        raise LabError(f"Install required tools before deployment: {', '.join(missing)}")


def runtime_preflight():
    require_tools("trivy", "kubectl", "kubelogin")
    if sys.version_info < (3, 10):
        raise LabError("Activate the documented Python 3.12+ virtual environment for bootstrap")
    run([sys.executable, "-c",
         "import pyodbc, azure.identity, sqlalchemy; "
         "assert 'ODBC Driver 18 for SQL Server' in pyodbc.drivers(), 'Install ODBC Driver 18 for SQL Server'"],
        timeout=30)


def lab_directory(config):
    identity = f"{config['deployment']['subscriptionId']}/{config['deployment']['resourceGroupName']}"
    return ROOT / ".lab" / str(uuid.uuid5(uuid.NAMESPACE_URL, identity))


def build_images(config, registry):
    require_tools("trivy")
    if run(["git", "status", "--porcelain", "--untracked-files=normal"]).strip():
        raise LabError("Commit source changes before building immutable commit-tagged images")
    commit = run(["git", "rev-parse", "HEAD"]).strip()
    name = registry["registryName"]
    server = registry["loginServer"]
    pool = registry.get("buildAgentPoolName")
    private_networking = config.get("network", {}).get("privateNetworkingEnabled", True)
    if private_networking and not pool:
        raise LabError("Redeploy network and acr to provision the private ACR build agent pool")
    if not private_networking and pool:
        raise LabError("Public networking cannot reuse a private build pool; select the new public lab")
    subscription = config["deployment"]["subscriptionId"]
    pool_args = ("--registry", name, "--name", pool, "--subscription", subscription)
    images = {}
    pool_started = False
    context_ready = False
    with tempfile.TemporaryDirectory(prefix="lab-acr-") as temporary:
        directory = Path(temporary)
        context = directory / "source"
        env = {key: value for key, value in os.environ.items()
               if key not in {"TRIVY_USERNAME", "TRIVY_PASSWORD", "TRIVY_REGISTRY_TOKEN"}}
        env["DOCKER_CONFIG"] = str(directory / "registry-auth")
        try:
            existing = az_json("acr", "repository", "list", "--name", name, "--subscription", subscription)
            for service in ("catalog", "inventory"):
                repository = f"{service}-api"
                tag = f"{repository}:{commit}"
                tags = az_json("acr", "repository", "show-tags", "--name", name,
                               "--repository", repository, "--subscription", subscription) if repository in existing else []
                if commit not in tags:
                    if not context_ready:
                        if pool and az_json("acr", "agentpool", "show", *pool_args)["count"] != 0:
                            raise LabError("Build pool is already active; finish the existing build before retrying")
                        # Export only committed service sources; never upload ignored local files.
                        archive = directory / "source.tar"
                        run(["git", "archive", "--format=tar", "--output", archive, f"{commit}:services"])
                        context.mkdir()
                        with tarfile.open(archive) as source:
                            source.extractall(context, filter="data")
                        context_ready = True
                        if pool:
                            pool_started = True
                            az("acr", "agentpool", "update", *pool_args, "--count", "1")
                    print(f"Building {service} remotely with ACR Tasks for linux/amd64")
                    az("acr", "build", "--registry", name, "--subscription", subscription,
                       *(("--agent-pool", pool) if pool else ()), "--platform", "linux/amd64",
                       "--file", context / service / "Dockerfile", "--image", tag, "--timeout", "3600", context)
                metadata = az_json("acr", "repository", "show", "--name", name, "--image", tag,
                                   "--subscription", subscription)
                digest = metadata["digest"]
                if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
                    raise LabError(f"Registry returned an invalid image digest for {service}")
                image = f"{server}/{repository}@{digest}"
                token = az_json("acr", "login", "--name", name, "--subscription", subscription,
                                "--expose-token")["accessToken"]
                run(["trivy", "registry", "login", "--username", "00000000-0000-0000-0000-000000000000",
                     "--password-stdin", server], env=env, input_text=token, timeout=60)
                report = lab_directory(config) / f"{service}-scan.txt"
                report.parent.mkdir(parents=True, exist_ok=True)
                print(f"Scanning {image}; report: {report}")
                try:
                    run(["trivy", "image", "--image-src", "remote", "--scanners", "vuln",
                         "--severity", "HIGH,CRITICAL", "--exit-code", "1", "--no-progress",
                         "--output", report, image], env=env, timeout=900)
                except LabError as exc:
                    raise LabError(
                        f"{service} image scan failed; no new runtime image manifest was saved. "
                        f"Check {report} for HIGH/CRITICAL findings, or the scanner error below "
                        f"if scanning could not complete.\n{exc}"
                    ) from exc
                az("acr", "repository", "update", "--name", name, "--image", tag,
                   "--write-enabled", "false", "--subscription", subscription)
                images[service] = image
        finally:
            if pool_started:
                az("acr", "agentpool", "update", *pool_args, "--count", "0")
    write_private(lab_directory(config) / "images.json", json.dumps(images))
    print("Both ACR images passed scanning; immutable digest references saved locally.")
    return images


def cluster_environment(config, cluster):
    require_tools("kubectl", "kubelogin")
    directory = lab_directory(config)
    directory.mkdir(parents=True, exist_ok=True)
    kubeconfig = directory / "kubeconfig"
    # AKS renames both the context and cluster entry when --context is supplied.
    context = cluster["clusterName"]
    az("aks", "get-credentials", *scope(config), "--name", cluster["clusterName"],
       "--file", kubeconfig, "--context", context, "--overwrite-existing")
    os.chmod(kubeconfig, 0o600)
    env = {**os.environ, "KUBECONFIG": str(kubeconfig), "KUBE_CONTEXT": context}
    run(["kubelogin", "convert-kubeconfig", "-l", "azurecli"], env=env, timeout=60)
    return env


def destroy(config, confirmation):
    deployment = config["deployment"]
    if confirmation != deployment["resourceGroupName"]:
        raise LabError("Destructive cleanup requires CONFIRM=<exact workshop resource group>; SQL data will be lost")
    check_group(config)
    az("group", "delete", "--subscription", deployment["subscriptionId"],
       "--name", deployment["resourceGroupName"], "--yes")
    print("Workshop resource group deleted. Review retained soft-deleted resources separately.")


def parser():
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--params", default="infra/parameters/local.bicepparam")
    commands = result.add_subparsers(dest="action", required=True)
    for name in ("check", "test", "plan", "images", "bootstrap", "render", "apps", "smoke", "reset"):
        commands.add_parser(name)
    sub = commands.add_parser("traffic")
    sub.add_argument("--count", type=int, default=30)
    sub.add_argument("--interval", type=float, default=5)
    sub.add_argument("--duration", type=int, default=0)
    sub = commands.add_parser("health-check")
    sub.add_argument("--expected-state", choices=("Healthy", "Degraded", "Unhealthy"), default="Healthy")
    for name in ("deploy", "what-if"):
        sub = commands.add_parser(name)
        sub.add_argument("--component", choices=["all", *DEPENDENCIES], default="all")
        sub.add_argument("--enable-health-model", action="store_true")
    sub = commands.add_parser("destroy")
    sub.add_argument("--confirm", default="")
    sub = commands.add_parser("fault")
    sub.add_argument("--service", choices=("inventory", "catalog"), default="catalog")
    sub.add_argument("--error-rate", type=float, default=0)
    sub.add_argument("--latency-ms", type=int, default=0)
    return result


def main(argv=None):
    args = parser().parse_args(argv)
    try:
        if args.action == "traffic":
            if (not 1 <= args.count <= 1000 or not 0 <= args.interval <= 60
                    or not 0 <= args.duration <= 3600
                    or (args.duration and not 5 <= args.interval <= 60)):
                raise LabError("Traffic requires COUNT=1..1000, DURATION=0..3600, INTERVAL=0..60 (5..60 for timed runs)")
        if args.action == "plan":
            print(" -> ".join(name for name in COMPONENTS if name != "health-model"))
            print("Then: images -> bootstrap -> apps -> smoke -> health-model")
            print("Health model included in full deployment. HTTPS: deferred.")
            return 0
        if args.action == "check":
            local_check()
            return 0
        if args.action == "test":
            run_tests()
            return 0
        bicep_preflight()
        config = load_config(args.params)
        component = getattr(args, "component", "context")
        validate_config(config, component)
        if component == "health-model" and not args.enable_health_model:
            raise LabError("For component-only health-model deployment, set ENABLE_HEALTH_MODEL=1")
        if args.action == "deploy" and component == "all":
            runtime_preflight()
        check_account(config)
        if args.action == "destroy":
            destroy(config, args.confirm)
            return 0
        if args.action in ("deploy", "what-if"):
            check_providers(config, component)
        check_group(config, create=args.action == "deploy")
        if args.action == "health-check":
            health_report(config, expected_state=args.expected_state)
            return 0
        if args.action in ("deploy", "what-if"):
            if args.action == "what-if" and component == "all":
                deploy_component(config, args.params, "main", what_if=True)
                return 0
            selected = tuple(name for name in COMPONENTS if name != "health-model") if component == "all" else (component,)
            for name in selected:
                deploy_component(config, args.params, name, what_if=args.action == "what-if")
            if args.action == "deploy" and component == "all":
                runtime_actions(config, ("images", "bootstrap", "apps", "smoke"), args)
                deploy_component(config, args.params, "health-model")
        else:
            runtime_actions(config, (args.action,), args)
        return 0
    except (LabError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


def runtime_actions(config, actions, args):
    required = {
        "images": ("acr",),
        "bootstrap": ("sql",),
        "apps": ("network", "aks", "sql", "monitoring"),
        "render": ("network", "aks", "sql", "monitoring"),
        "smoke": ("afd",),
        "traffic": ("afd",),
        "fault": ("aks",),
        "reset": ("aks",),
    }
    directory = lab_directory(config)
    config_path = directory / "config.json"
    state_path = directory / "state.json"
    write_private(config_path, json.dumps(config))
    for action in actions:
        state = {name: outputs(config, name) for name in required[action]}
        if action in ("apps", "render") and not config.get("network", {}).get("privateNetworkingEnabled", True):
            state["apim"] = outputs(config, "apim")
        if action == "images":
            build_images(config, state["acr"])
            continue
        env = dict(os.environ)
        if action in ("apps", "fault", "reset"):
            env = cluster_environment(config, state["aks"])
        if action in ("apps", "render"):
            image_path = directory / "images.json"
            if not image_path.is_file():
                raise LabError("No image digests for this environment; run make images first")
            state["images"] = json.loads(image_path.read_text())
        write_private(state_path, json.dumps(state))
        command = "apply" if action == "apps" else action
        arguments = [
            sys.executable, ROOT / "scripts/runtime.py", command,
            "--config", config_path, "--state", state_path,
        ]
        if action != "render":
            arguments.append("--execute")
        if action in ("smoke", "traffic"):
            arguments += ["--url", state["afd"]["endpointUrl"]]
        timeout = 1800
        if action == "traffic":
            arguments += ["--count", args.count, "--interval", args.interval, "--duration", args.duration]
            timeout = args.duration + 120 if args.duration else args.count * (90 + args.interval) + 30
        if action == "fault":
            arguments += ["--service", args.service, "--error-rate", args.error_rate,
                          "--latency-ms", args.latency_ms]
        result = run(arguments, env=env, timeout=timeout).strip()
        if action == "render":
            manifest = directory / "runtime.json"
            write_private(manifest, result + "\n")
            print(f"Rendered manifests: {manifest}")
        else:
            print(result)
        if action == "apps":
            annotate_health(config, "Application rollout completed")
        elif action == "fault":
            annotate_health(config, f"Fault configured: errorRate={args.error_rate}, latencyMs={args.latency_ms}",
                            f"{args.service}-api")
        elif action == "reset":
            annotate_health(config, "Fault reset completed")


if __name__ == "__main__":
    sys.exit(main())
