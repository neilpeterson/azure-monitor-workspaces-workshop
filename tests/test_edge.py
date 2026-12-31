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

    def test_origin_check_precedes_auth_and_probe_exception_is_exact(self):
        policy = ET.parse(APIM / "global-policy.xml").getroot()
        inbound = policy.find("inbound")
        origin, auth = inbound.findall("choose")
        self.assertIs(inbound[0], origin)
        self.assertIn('GetValueOrDefault("X-Azure-FDID", "") != "__FRONT_DOOR_ID__"', origin.find("when").attrib["condition"])
        self.assertEqual(origin.find(".//set-status").attrib["code"], "403")
        auth_when = auth.find("when")
        self.assertEqual(
            auth_when.attrib["condition"],
            '@(context.Api.Id != "edge-health" || context.Operation.Id != "probe")',
        )
        jwt = auth_when.find("validate-jwt")
        self.assertEqual(jwt.attrib["require-signed-tokens"], "true")
        self.assertEqual(jwt.attrib["require-expiration-time"], "true")
        self.assertEqual(jwt.attrib["header-name"], "Authorization")
        claims = {claim.attrib["name"]: claim for claim in jwt.findall("./required-claims/claim")}
        self.assertEqual(set(claims), {"tid", "scp", "oid"})
        self.assertEqual(claims["scp"].attrib["separator"], " ")
        self.assertIsNotNone(jwt.find("audiences/audience"))
        self.assertIsNotNone(jwt.find("issuers/issuer"))
        strip = inbound.find("set-header[@name='Authorization']")
        self.assertEqual(strip.attrib["exists-action"], "delete")
        self.assertGreater(list(inbound).index(strip), list(inbound).index(auth))
        self.assertIsNotNone(auth_when.find("rate-limit-by-key"))
        self.assertEqual(policy.find("./backend/forward-request").attrib["timeout"], "30")


class CompiledEdgeContracts(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.templates = {}
        for component in ("afd", "apim", "sre-agent"):
            build = subprocess.run(
                ["az", "bicep", "build", "--file", str(ROOT / f"infra/{component}/main.bicep"), "--stdout"],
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
        self.assertEqual(origin["properties"]["hostName"], "[parameters('apimHostname')]")
        self.assertTrue(origin["properties"]["enforceCertificateNameCheck"])
        self.assertNotIn("sharedPrivateLinkResource", origin["properties"])
        route = self.resources("afd", "Microsoft.Cdn/profiles/afdEndpoints/routes")[0]["properties"]
        self.assertEqual(route["supportedProtocols"], ["Https"])
        self.assertEqual(route["forwardingProtocol"], "HttpsOnly")
        self.assertNotIn("cacheConfiguration", route)
        self.assertEqual(set(route["patternsToMatch"]), {"/stock", "/stock/*", "/edge-health"})
        self.assertTrue(self.resources("afd", "Microsoft.Cdn/profiles/securityPolicies"))

    def test_apim_exposes_only_one_probe_operation_and_redacts_telemetry(self):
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
        self.assertEqual(properties["actionConfiguration"]["mode"], "ReadOnly")
        self.assertFalse(set(properties) & {"knowledgeGraphConfiguration", "incidentManagementConfiguration", "agentIdentity", "mcpServers", "logConfiguration"})
        roles = self.resources("sre-agent", "Microsoft.Authorization/roleAssignments")
        self.assertEqual(len(roles), 1)
        self.assertIn("Microsoft.App/agents", roles[0]["scope"])
        self.assertEqual(roles[0]["properties"]["principalId"], "[parameters('operatorPrincipalId')]")
        self.assertNotIn("connectionString", self.templates["sre-agent"]["outputs"])
        self.assertNotIn("applicationInsightsConnectionString", self.templates["sre-agent"]["parameters"])
        self.assertNotIn("applicationInsightsAppId", self.templates["sre-agent"]["parameters"])


if __name__ == "__main__":
    unittest.main()
