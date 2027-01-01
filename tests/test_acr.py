import io
import json
from pathlib import Path
import subprocess
import tarfile

import pytest

from scripts import lab


@pytest.fixture
def builds(tmp_path, monkeypatch):
    commit = "a" * 40
    registry = {"registryName": "testregistry", "loginServer": "testregistry.azurecr.io",
                "buildAgentPoolName": "build"}
    config = {"deployment": {"subscriptionId": "test-subscription"}}
    calls = []
    options = {"existing": False, "fail_build": False, "fail_scan": False,
               "pool_count": 0, "digest": "sha256:" + "b" * 64}

    def run(args, **kwargs):
        args = list(map(str, args))
        calls.append((args, kwargs))
        if args[:2] == ["git", "status"]:
            return ""
        if args[:2] == ["git", "rev-parse"]:
            return commit
        if args[:2] == ["git", "archive"]:
            assert args[-1] == f"{commit}:services"
            with tarfile.open(args[args.index("--output") + 1], "w") as archive:
                for name in ("catalog/Dockerfile", "inventory/Dockerfile", "shared/__init__.py"):
                    data = b"test source"
                    item = tarfile.TarInfo(name)
                    item.size = len(data)
                    archive.addfile(item, io.BytesIO(data))
        if args[:2] == ["trivy", "image"] and options["fail_scan"]:
            raise lab.LabError("HIGH vulnerability found")
        return ""

    def az(*args):
        args = list(map(str, args))
        calls.append((["az", *args], {}))
        if args[:2] == ["acr", "build"]:
            context = Path(args[-1])
            assert (context / "shared/__init__.py").is_file()
            assert (context / args[args.index("--file") + 1]).is_file()
            if options["fail_build"]:
                raise lab.LabError("Remote build failed")
        return ""

    def az_json(*args):
        az(*args)
        if args[:3] == ("acr", "repository", "list"):
            return ["catalog-api", "inventory-api"] if options["existing"] else []
        if args[:3] == ("acr", "repository", "show-tags"):
            return [commit]
        if args[:3] == ("acr", "repository", "show"):
            return {"digest": options["digest"]}
        if args[:3] == ("acr", "agentpool", "show"):
            return {"count": options["pool_count"]}
        if args[:2] == ("acr", "login"):
            assert "--expose-token" in args
            return {"accessToken": "test-registry-token"}
        pytest.fail(f"Unexpected Azure call: {args}")

    monkeypatch.setattr(lab, "run", run)
    monkeypatch.setattr(lab, "az", az)
    monkeypatch.setattr(lab, "az_json", az_json)
    monkeypatch.setattr(lab, "require_tools", lambda *tools: calls.append((["tools", *tools], {})))
    monkeypatch.setattr(lab, "lab_directory", lambda config: tmp_path)
    return config, registry, options, calls, tmp_path


def test_remote_builds_scan_exact_digests_without_docker(builds):
    config, registry, _, calls, directory = builds
    images = lab.build_images(config, registry)
    assert json.loads((directory / "images.json").read_text()) == images
    commands = [args for args, _ in calls]
    builds = [args for args in commands if args[:3] == ["az", "acr", "build"]]
    assert len(builds) == 2
    for args in builds:
        assert args[args.index("--agent-pool") + 1] == "build"
        assert args[args.index("--platform") + 1] == "linux/amd64"
        assert args[args.index("--subscription") + 1] == "test-subscription"
        assert Path(args[args.index("--file") + 1]).is_absolute()
        assert not Path(args[-1]).exists()
    scans = [(args, kwargs) for args, kwargs in calls if args[:2] == ["trivy", "image"]]
    assert {args[-1] for args, _ in scans} == set(images.values())
    for args, kwargs in scans:
        assert args[args.index("--image-src") + 1] == "remote"
        assert args[args.index("--severity") + 1] == "HIGH,CRITICAL"
        assert args[args.index("--exit-code") + 1] == "1"
        assert not Path(kwargs["env"]["DOCKER_CONFIG"]).parent.exists()
    logins = [(args, kwargs) for args, kwargs in calls if args[:3] == ["trivy", "registry", "login"]]
    assert len(logins) == 2
    assert all(kwargs["input_text"] == "test-registry-token" for _, kwargs in logins)
    assert all("test-registry-token" not in arg for args in commands for arg in args)
    assert not any("docker" in args for args in commands)
    scales = [args[-1] for args in commands if args[:4] == ["az", "acr", "agentpool", "update"]]
    assert scales == ["1", "0"]


def test_existing_images_are_rescanned_without_starting_pool(builds):
    config, registry, options, calls, _ = builds
    options["existing"] = True
    lab.build_images(config, registry)
    commands = [args for args, _ in calls]
    assert not any(args[:3] == ["az", "acr", "build"] for args in commands)
    assert not any(args[:3] == ["az", "acr", "agentpool"] for args in commands)
    assert len([args for args in commands if args[:2] == ["trivy", "image"]]) == 2


def test_public_builds_use_hosted_tasks_without_a_private_pool(builds):
    config, registry, _, calls, directory = builds
    config["network"] = {"privateNetworkingEnabled": False}
    registry["buildAgentPoolName"] = ""
    images = lab.build_images(config, registry)
    commands = [args for args, _ in calls]
    assert len(images) == 2
    assert json.loads((directory / "images.json").read_text()) == images
    remote = [args for args in commands if args[:3] == ["az", "acr", "build"]]
    assert len(remote) == 2 and all("--agent-pool" not in args for args in remote)
    assert not any(args[:3] == ["az", "acr", "agentpool"] for args in commands)
    assert len([args for args in commands if args[:2] == ["trivy", "image"]]) == 2


def test_private_builds_still_require_a_private_pool(builds):
    config, registry, _, _, _ = builds
    registry["buildAgentPoolName"] = ""
    with pytest.raises(lab.LabError, match="private ACR"):
        lab.build_images(config, registry)


def test_scan_failure_identifies_report_and_preserves_scanner_error(builds):
    config, registry, options, _, directory = builds
    options["fail_scan"] = True
    with pytest.raises(lab.LabError) as error:
        lab.build_images(config, registry)
    message = str(error.value)
    assert str(directory / "catalog-scan.txt") in message
    assert "HIGH vulnerability found" in message
    assert "no new runtime image manifest was saved" in message


@pytest.mark.parametrize("failure", ["fail_build", "fail_scan"])
def test_failure_scales_down_pool_and_does_not_publish_runtime_digests(builds, failure):
    config, registry, options, calls, directory = builds
    options[failure] = True
    with pytest.raises(lab.LabError):
        lab.build_images(config, registry)
    assert calls[-1][0][:4] == ["az", "acr", "agentpool", "update"]
    assert calls[-1][0][-2:] == ["--count", "0"]
    assert not (directory / "images.json").exists()
    assert not any(args[:4] == ["az", "acr", "repository", "update"] for args, _ in calls)


def test_active_pool_is_not_scaled_or_reused(builds):
    config, registry, options, calls, _ = builds
    options["pool_count"] = 1
    with pytest.raises(lab.LabError, match="already active"):
        lab.build_images(config, registry)
    assert not any(args[:4] == ["az", "acr", "agentpool", "update"] for args, _ in calls)


def test_invalid_digest_is_not_scanned_or_deployed(builds):
    config, registry, options, calls, directory = builds
    options.update(existing=True, digest="not-a-digest")
    with pytest.raises(lab.LabError, match="invalid image digest"):
        lab.build_images(config, registry)
    assert not any(args[:2] == ["trivy", "image"] for args, _ in calls)
    assert not (directory / "images.json").exists()


@pytest.fixture(scope="module")
def templates():
    return {component: json.loads(subprocess.run(
        ["az", "bicep", "build", "--file", str(lab.ROOT / f"infra/{component}/main.bicep"), "--stdout"],
        check=True, text=True, capture_output=True,
    ).stdout) for component in ("acr", "network", "aks")}


def resources(template, resource_type):
    items = template["resources"]
    return [item for item in (items.values() if isinstance(items, dict) else items)
            if item["type"] == resource_type]


def test_remote_pool_preserves_registry_firewall_and_private_connectivity(templates):
    acr = templates["acr"]
    registry = resources(acr, "Microsoft.ContainerRegistry/registries")[0]["properties"]
    assert registry["networkRuleBypassOptions"] == "None"
    assert registry["networkRuleSet"]["defaultAction"] == "[if(parameters('privateNetworkingEnabled'), 'Deny', 'Allow')]"
    assert "if(parameters('privateNetworkingEnabled')" in registry["networkRuleSet"]["ipRules"]
    assert "parameters('developerIpAddress')" in registry["networkRuleSet"]["ipRules"]
    assert resources(acr, "Microsoft.ContainerRegistry/registries/agentPools")[0]["condition"] == "[parameters('privateNetworkingEnabled')]"
    pool = resources(acr, "Microsoft.ContainerRegistry/registries/agentPools")[0]["properties"]
    assert pool["count"] == 1
    assert pool["virtualNetworkSubnetResourceId"] == "[parameters('buildSubnetResourceId')]"
    network = templates["network"]
    vnet = resources(network, "Microsoft.Network/virtualNetworks")[0]
    assert all(s["properties"]["defaultOutboundAccess"] is False for s in vnet["properties"]["subnets"])
    subnet = next(s["properties"] for s in vnet["properties"]["subnets"] if s["name"] == "acr-build")
    assert not subnet["defaultOutboundAccess"]
    assert "natGateway" in subnet and "networkSecurityGroup" in subnet
    assert resources(network, "Microsoft.Network/natGateways")
    apim = next(s["properties"] for s in vnet["properties"]["subnets"] if s["name"] == "apim")
    assert apim["natGateway"] == subnet["natGateway"]


def test_network_rules_have_unique_names_and_supported_dns_allow_target(templates):
    variables = templates["network"]["variables"]
    apim_rules = variables["apimInboundRules"] + variables["apimOutboundRules"]
    assert len({rule["name"] for rule in apim_rules}) == len(apim_rules)
    for rules in (variables["apimOutboundRules"], variables["buildOutboundRules"]):
        dns = next(rule for rule in rules if rule["name"] == "Dns")
        # AzurePlatformDNS is valid only on deny rules, not allow rules.
        assert dns["destination"] == "168.63.129.16"


def test_tagged_egress_uses_colocated_ips_and_scoped_aks_permissions(templates):
    network, aks = templates["network"], templates["aks"]
    nat_ip = resources(network, "Microsoft.Network/publicIPAddresses")[0]
    aks_ip = resources(aks, "Microsoft.Network/publicIPAddresses")[0]
    nat = resources(network, "Microsoft.Network/natGateways")[0]
    cluster = resources(aks, "Microsoft.ContainerService/managedClusters")[0]
    for ip in (nat_ip, aks_ip):
        assert ip["location"] == nat["location"] == cluster["location"]
        assert "uniqueString(parameters('publicIpTag'))" in ip["name"]
    assert "empty(parameters('publicIpTag'))" in nat_ip["properties"]["ipTags"]
    assert "'FirstPartyUsage'" in nat_ip["properties"]["ipTags"]
    assert aks_ip["condition"] == "[variables('explicitOutboundIp')]"
    assert aks["variables"]["explicitOutboundIp"] == "[or(not(parameters('privateNetworkingEnabled')), not(empty(parameters('publicIpTag'))))]"
    assert "if(empty(parameters('publicIpTag')), createArray()" in aks_ip["properties"]["ipTags"]
    assert "'FirstPartyUsage'" in aks_ip["properties"]["ipTags"]
    profile = cluster["properties"]["networkProfile"]["loadBalancerProfile"]
    assert profile.startswith("[if(variables('explicitOutboundIp'), createObject('outboundIPs'")
    assert "createObject('managedOutboundIPs'" in profile
    assert "createObject('outboundIPs'" in profile
    assert "resourceId('Microsoft.Network/publicIPAddresses'" in profile
    access = next(role for role in resources(aks, "Microsoft.Authorization/roleAssignments")
                  if "Microsoft.Network/publicIPAddresses" in role.get("scope", ""))
    assert access["condition"] == aks_ip["condition"]
    assert "control-plane" in access["properties"]["principalId"]
    assert any("publicIPAddresses" in dependency and "roleAssignments" in dependency
               for dependency in cluster["dependsOn"])
    assert all("'enableNodePublicIP', false" in pool for pool in cluster["properties"]["agentPoolProfiles"])


def test_first_party_tags_add_only_a_missing_leading_slash(templates):
    expected = (
        "[if(or(empty(parameters('publicIpTag')), startsWith(parameters('publicIpTag'), '/')), "
        "parameters('publicIpTag'), format('/{0}', parameters('publicIpTag')))]"
    )
    for component in ("network", "aks"):
        assert templates[component]["variables"]["publicIpTagValue"] == expected
    nat_ip = resources(templates["network"], "Microsoft.Network/publicIPAddresses")[0]
    assert "variables('publicIpTagValue')" in nat_ip["properties"]["ipTags"]
