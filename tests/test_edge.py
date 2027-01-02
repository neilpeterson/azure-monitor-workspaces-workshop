"""Offline edge-contract checks; these do not claim live Azure validation."""

import ast
import json
from pathlib import Path
import subprocess
import unittest
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]
APIM = ROOT / "infra/apim"


class EdgePolicies(unittest.TestCase):
    def test_public_contract_matches_only_inventory_business_operations(self):
        tree = ast.parse((ROOT / "services/inventory/app/api.py").read_text())
        actual = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                for decorator in node.decorator_list:
                    if (
                        isinstance(decorator, ast.Call)
                        and isinstance(decorator.func, ast.Attribute)
                        and isinstance(decorator.func.value, ast.Name)
                        and decorator.func.value.id == "app"
                        and decorator.func.attr in {"get", "post", "put", "patch", "delete"}
                    ):
                        actual.add((decorator.args[0].value, decorator.func.attr))
        contract = json.loads((APIM / "inventory.openapi.json").read_text())
        imported = {
            (path, method)
            for path, item in contract["paths"].items()
            for method in item
            if method != "parameters"
        }
        self.assertEqual(imported, actual)
        self.assertFalse(any(path.startswith(("/health", "/ready", "/docs")) for path, _ in imported))

    def test_every_child_policy_preserves_all_global_sections(self):
        for name in ("api-policy.xml", "probe-policy.xml"):
            with self.subTest(policy=name):
                policy = ET.parse(APIM / name).getroot()
                for section in ("inbound", "backend", "outbound", "on-error"):
                    self.assertEqual(policy.find(section)[0].tag, "base")
        probe = ET.parse(APIM / "probe-policy.xml").getroot()
        self.assertEqual(probe.find("./inbound/rewrite-uri").attrib["template"], "/readyz")
        self.assertIsNone(probe.find(".//return-response"))

    def test_anonymous_api_keeps_origin_guard_and_probe_rate_limit_exception(self):
        policy = ET.parse(APIM / "global-policy.xml").getroot()
        inbound = policy.find("inbound")
        origin, rate_limit = inbound.findall("choose")
        self.assertIs(inbound[0], origin)
        self.assertIn('GetValueOrDefault("X-Azure-FDID", "") != "__FRONT_DOOR_ID__"', origin.find("when").attrib["condition"])
        self.assertEqual(origin.find(".//set-status").attrib["code"], "403")
        rate_when = rate_limit.find("when")
        self.assertEqual(
            rate_when.attrib["condition"],
            '@(context.Api.Id != "edge-health" || context.Operation.Id != "probe")',
        )
        self.assertIsNone(policy.find(".//validate-jwt"))
        self.assertEqual(
            rate_when.find("rate-limit-by-key").attrib["counter-key"],
            '@("anonymous:" + context.Api.Id)',
        )
        strip = inbound.find("set-header[@name='Authorization']")
        self.assertEqual(strip.attrib["exists-action"], "delete")
        self.assertGreater(list(inbound).index(strip), list(inbound).index(rate_limit))
        self.assertEqual(policy.find("./backend/forward-request").attrib["timeout"], "30")


class CompiledEdgeContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = {}
        for component in ("afd", "apim", "sre-agent", "private-origin", "network"):
            path = "afd/private-origin.bicep" if component == "private-origin" else f"{component}/main.bicep"
            build = subprocess.run(
                ["az", "bicep", "build", "--file", str(ROOT / "infra" / path), "--stdout"],
                check=True,
                text=True,
                capture_output=True,
                cwd=ROOT,
            )
            cls.templates[component] = json.loads(build.stdout)

    def resources(self, component, resource_type):
        resources = self.templates[component]["resources"]
        if isinstance(resources, dict):
            resources = resources.values()
        return [r for r in resources if r["type"] == resource_type]

    def test_afd_origin_is_independent_https_and_uncached(self):
        origin = self.resources("afd", "Microsoft.Cdn/profiles/originGroups/origins")[0]
        self.assertEqual(origin["condition"], "[not(variables('usePrivateLink'))]")
        self.assertEqual(origin["properties"]["hostName"], "[variables('apimHostname')]")
        self.assertTrue(origin["properties"]["enforceCertificateNameCheck"])
        self.assertNotIn("sharedPrivateLinkResource", origin["properties"])
        route = self.resources("afd", "Microsoft.Cdn/profiles/afdEndpoints/routes")[0]["properties"]
        self.assertEqual(route["supportedProtocols"], ["Https"])
        self.assertEqual(route["forwardingProtocol"], "HttpsOnly")
        self.assertNotIn("cacheConfiguration", route)
        self.assertEqual(set(route["patternsToMatch"]), {"/stock", "/stock/*", "/edge-health"})
        self.assertTrue(self.resources("afd", "Microsoft.Cdn/profiles/securityPolicies"))

    def test_premium_origin_has_only_private_https_routing(self):
        origin = self.resources("private-origin", "Microsoft.Cdn/profiles/originGroups/origins")[0]
        properties = origin["properties"]
        self.assertTrue(properties["enforceCertificateNameCheck"])
        self.assertEqual(properties["hostName"], properties["originHostHeader"])
        self.assertEqual(properties["sharedPrivateLinkResource"], {
            "privateLink": {"id": "[parameters('apimResourceId')]"},
            "groupId": "Gateway",
            "privateLinkLocation": "[parameters('privateLinkLocation')]",
            "requestMessage": "[parameters('requestMessage')]",
        })
        route = self.resources("private-origin", "Microsoft.Cdn/profiles/afdEndpoints/routes")[0]["properties"]
        self.assertEqual(route["supportedProtocols"], ["Https"])
        self.assertEqual(route["forwardingProtocol"], "HttpsOnly")
        self.assertNotIn("cacheConfiguration", route)
        self.assertEqual(set(route["patternsToMatch"]), {"/stock", "/stock/*", "/edge-health"})

    def test_premium_subnet_delegation_and_classic_security_are_conditional(self):
        vnet = self.resources("network", "Microsoft.Network/virtualNetworks")[0]
        subnet = next(s["properties"] for s in vnet["properties"]["subnets"] if s["name"] == "apim")
        self.assertIn("variables('privateApim')", subnet["delegations"])
        self.assertIn("Microsoft.ApiManagement/service", subnet["delegations"])
        self.assertFalse(subnet["defaultOutboundAccess"])
        self.assertIn("natGateway", subnet)
        properties = self.resources("apim", "Microsoft.ApiManagement/service")[0]["properties"]
        self.assertEqual(self.templates["apim"]["variables"]["usePrivateLink"], "[equals(parameters('config').apim.skuName, 'PremiumV2')]")
        self.assertIn("if(variables('usePrivateLink'), 'Internal', 'External')", properties)
        self.assertIn("parameters('disablePublicNetworkAccess')", properties)
        self.assertIn("if(not(variables('usePrivateLink')), createObject('customProperties'", properties)
        self.assertNotIn("Internet", str(self.templates["network"]["variables"]["premiumApimOutboundRules"]))

    def test_apim_wildcard_ports_use_singular_property_without_changing_numeric_ranges(self):
        nsg = next(resource for resource in self.resources("network", "Microsoft.Network/networkSecurityGroups")
                   if "-apim" in resource["name"])
        self.assertIn(
            "if(contains(lambdaVariables('rule').ports, '*'), "
            "createObject('destinationPortRange', '*'), "
            "createObject('destinationPortRanges', lambdaVariables('rule').ports))",
            nsg["properties"]["securityRules"],
        )

    def test_apim_exposes_only_one_probe_operation_and_redacts_telemetry(self):
        for api in self.resources("apim", "Microsoft.ApiManagement/service/apis"):
            self.assertFalse(api["properties"]["subscriptionRequired"])
        operations = self.resources("apim", "Microsoft.ApiManagement/service/apis/operations")
        self.assertEqual(len(operations), 1)
        self.assertEqual(operations[0]["properties"]["method"], "GET")
        self.assertEqual(operations[0]["properties"]["urlTemplate"], "/")
        for diagnostic in self.resources("apim", "Microsoft.ApiManagement/service/diagnostics"):
            for side in ("frontend", "backend"):
                for direction in ("request", "response"):
                    message = diagnostic["properties"][side][direction]
                    self.assertEqual(message["body"]["bytes"], 0)
                    self.assertNotIn("authorization", [h.lower() for h in message["headers"]])
        logger = next(r for r in self.resources("apim", "Microsoft.ApiManagement/service/loggers") if r["properties"]["loggerType"] == "applicationInsights")
        self.assertEqual(logger["properties"]["credentials"]["identityClientId"], "SystemAssigned")

    def test_sre_has_no_workload_permissions_or_integrations(self):
        agent = self.resources("sre-agent", "Microsoft.App/agents")[0]
        properties = agent["properties"]
        self.assertEqual(properties["actionConfiguration"]["mode"], "Review")
        self.assertFalse(set(properties) & {"knowledgeGraphConfiguration", "incidentManagementConfiguration", "agentIdentity", "mcpServers", "logConfiguration"})
        roles = self.resources("sre-agent", "Microsoft.Authorization/roleAssignments")
        self.assertEqual(len(roles), 1)
        self.assertIn("Microsoft.App/agents", roles[0]["scope"])
        self.assertEqual(roles[0]["properties"]["principalId"], "[variables('operatorPrincipalId')]")
        self.assertNotIn("connectionstring", json.dumps(self.templates["sre-agent"]["outputs"]).lower())
        self.assertEqual(set(self.templates["sre-agent"]["parameters"]), {"config"})


if __name__ == "__main__":
    unittest.main()
