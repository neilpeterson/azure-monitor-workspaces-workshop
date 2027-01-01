"""Offline public-mode infrastructure contracts; not Azure deployment evidence."""

import json
import subprocess

import pytest

from scripts import lab


def resources(template, resource_type):
    items = template["resources"]
    return [item for item in (items.values() if isinstance(items, dict) else items)
            if item["type"] == resource_type]


def module(template, name):
    return next(item for item in resources(template, "Microsoft.Resources/deployments")
                if item["name"] == name)


@pytest.fixture(scope="module")
def public_deployment():
    binding = lab.parameter_binding(lab.ROOT / "infra/parameters/public.example.bicepparam", "main")
    compiled = json.loads(subprocess.run(
        ["az", "bicep", "build-params", "--file", str(binding), "--stdout"],
        check=True, text=True, capture_output=True,
    ).stdout)
    config = json.loads(compiled["parametersJson"])["parameters"]["config"]["value"]
    return json.loads(compiled["templateJson"]), config


def primitive(template, name):
    wrapper = module(template, "workshop-" + name)["properties"]["template"]
    return module(wrapper, name + "-resources")["properties"]["template"]


def test_public_example_disables_custom_network_and_keeps_aks_dependency(public_deployment):
    template, config = public_deployment
    assert config["network"]["privateNetworkingEnabled"] is False
    assert config["apim"]["skuName"] == "Developer"
    network = module(template, "workshop-network")["properties"]["template"]
    assert module(network, "network-resources")["condition"] == "[variables('privateNetworkingEnabled')]"
    assert network["variables"]["privateNetworkingEnabled"] == "[coalesce(tryGet(parameters('config').network, 'privateNetworkingEnabled'), true())]"
    apim = module(template, "workshop-apim")
    assert apim["properties"]["parameters"]["dependencies"]["value"]["aks"] == "[reference('aks').outputs.result.value]"
    aks = primitive(template, "aks")
    cluster = resources(aks, "Microsoft.ContainerService/managedClusters")[0]
    assert "if(parameters('privateNetworkingEnabled'), createObject('vnetSubnetID'" in cluster["properties"]["agentPoolProfiles"][0]
    assert module(aks, "[format('{0}-subnet-access', parameters('name'))]")["condition"] == "[parameters('privateNetworkingEnabled')]"


def test_public_acr_and_sql_have_no_private_endpoints_or_pool(public_deployment):
    template, _ = public_deployment
    for name in ("acr", "sql"):
        child = primitive(template, name)
        for kind in ("Microsoft.Network/privateEndpoints",
                     "Microsoft.Network/privateEndpoints/privateDnsZoneGroups"):
            assert resources(child, kind)
            assert all(item["condition"] == "[parameters('privateNetworkingEnabled')]"
                       for item in resources(child, kind))
    acr = primitive(template, "acr")
    assert resources(acr, "Microsoft.ContainerRegistry/registries/agentPools")[0]["condition"] == "[parameters('privateNetworkingEnabled')]"
    registry = resources(acr, "Microsoft.ContainerRegistry/registries")[0]["properties"]
    assert registry["networkRuleSet"]["defaultAction"] == "[if(parameters('privateNetworkingEnabled'), 'Deny', 'Allow')]"
    assert not registry["adminUserEnabled"] and not registry["anonymousPullEnabled"]
    sql = primitive(template, "sql")
    rule = next(item for item in resources(sql, "Microsoft.Sql/servers/firewallRules")
                if "AksOutboundOnly" in item["name"])
    assert "not(parameters('privateNetworkingEnabled'))" in rule["condition"]
    assert "not(equals(parameters('aksOutboundIpAddress'), '0.0.0.0'))" in rule["condition"]
    assert rule["properties"] == {"startIpAddress": "[parameters('aksOutboundIpAddress')]",
                                  "endIpAddress": "[parameters('aksOutboundIpAddress')]"}


def test_public_apim_disables_injection_and_front_door_private_link(public_deployment):
    template, _ = public_deployment
    apim = primitive(template, "apim")
    properties = resources(apim, "Microsoft.ApiManagement/service")[0]["properties"]
    assert "if(parameters('privateNetworkingEnabled'), if(equals(parameters('skuName'), 'PremiumV2'), 'Internal', 'External'), 'None')" in properties
    assert "if(parameters('privateNetworkingEnabled'), createObject('virtualNetworkConfiguration'" in properties
    wrapper = module(template, "workshop-apim")["properties"]["template"]
    assert "and(variables('privateNetworkingEnabled')" in module(wrapper, "afd-private-origin")["condition"]
    afd = module(template, "workshop-afd")["properties"]["template"]
    assert "privateNetworkingEnabled" in module(afd, "afd-resources")["properties"]["parameters"]["usePrivateLink"]["value"]


def test_public_sql_firewall_and_apim_backend_use_allocated_aks_addresses(public_deployment):
    template, _ = public_deployment
    for name, parameter, output in (("sql", "aksOutboundIpAddress", "outboundIpAddress"),
                                    ("apim", "gatewayIp", "gatewayPublicIpAddress")):
        wrapper = module(template, "workshop-" + name)["properties"]["template"]
        value = module(wrapper, name + "-resources")["properties"]["parameters"][parameter]
        assert "parameters('dependencies').aks." + output in value
