"""Offline checks of the deployable health graph and its opt-in boundary."""

import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "infra" / "health-model"


class HealthGraphTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.graph = json.loads((MODEL / "model.json").read_text())
        cls.children = {}
        for edge in cls.graph["relationships"]:
            cls.children.setdefault(edge["parent"], set()).add(edge["child"])

    def dependencies(self, entity, ancestors=frozenset()):
        self.assertNotIn(entity, ancestors, "Health dependency graph contains a cycle")
        result = {entity}
        for child in self.children.get(entity, ()):
            result |= self.dependencies(child, ancestors | {entity})
        return result

    def test_catalog_outage_only_reaches_adjustments(self):
        reads = self.dependencies("stock-read")
        adjustments = self.dependencies("stock-adjustment")
        for failed_entity in ("catalog-api", "catalog-sql"):
            with self.subTest(failed_entity=failed_entity):
                self.assertNotIn(failed_entity, reads)
                self.assertIn(failed_entity, adjustments)
        self.assertNotIn("catalog-api", self.dependencies("inventory-api"))

    def test_shared_dependencies_reach_both_operations(self):
        for operation in ("stock-read", "stock-adjustment"):
            with self.subTest(operation=operation):
                self.assertTrue(
                    {"front-door", "apim", "aks", "inventory-api", "inventory-sql"}
                    <= self.dependencies(operation)
                )

    def test_graph_has_no_missing_or_disconnected_entities(self):
        names = [entity["name"] for entity in self.graph["entities"]]
        self.assertEqual(len(names), len(set(names)))
        for edge in self.graph["relationships"]:
            self.assertIn(edge["parent"], names)
            self.assertIn(edge["child"], names)
        self.assertEqual(
            set(names),
            self.dependencies("stock-read") | self.dependencies("stock-adjustment"),
        )


@unittest.skipUnless(shutil.which("az"), "Azure CLI/Bicep is required for ARM compilation")
class HealthDeploymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        result = subprocess.run(
            ["az", "bicep", "build", "--file", str(MODEL / "main.bicep"), "--stdout"],
            text=True, capture_output=True, check=True,
        )
        cls.template = json.loads(result.stdout)

    def test_default_deployment_cannot_create_resources(self):
        self.assertIs(self.template["parameters"]["enableHealthModel"]["defaultValue"], False)
        resources = self.template["resources"]
        self.assertEqual(len(resources), 1)
        self.assertEqual(resources[0]["condition"], "[parameters('enableHealthModel')]")
        self.assertEqual(resources[0]["type"], "Microsoft.Resources/deployments")

    def test_composed_deployment_enables_model_and_wires_all_dependencies(self):
        result = subprocess.run(
            ["az", "bicep", "build", "--file", str(ROOT / "infra/deployments/main.bicep"), "--stdout"],
            text=True, capture_output=True, check=True,
        )
        template = json.loads(result.stdout)
        resources = template["resources"]
        if isinstance(resources, dict):
            resources = resources.values()
        health = next(item for item in resources if item["name"] == "workshop-health-model")
        self.assertNotIn("condition", health)
        params = health["properties"]["parameters"]
        self.assertTrue(params["enableHealthModel"]["value"])
        self.assertEqual(set(params["dependencies"]["value"]), {"monitoring", "aks", "sql", "afd", "apim"})
        self.assertIn("healthModel", template["outputs"]["result"]["value"])
    def test_root_rollup_treats_partial_loss_as_degraded(self):
        inner = self.template["resources"][0]["properties"]["template"]
        root = next(
            resource for resource in inner["resources"]
            if resource["type"] == "Microsoft.CloudHealth/healthmodels/entities"
            and "copy" not in resource
        )
        strategy = root["properties"]["signalGroups"]["dependencies"]
        self.assertEqual(strategy["aggregationType"], "MaxNotHealthy")
        self.assertIs(strategy["ignoreUnknown"], False)
        for unavailable, expected in ((0, "Healthy"), (1, "Degraded"), (2, "Unhealthy")):
            actual = (
                "Unhealthy" if unavailable >= strategy["unhealthyThreshold"]
                else "Degraded" if unavailable >= strategy["degradedThreshold"]
                else "Healthy"
            )
            self.assertEqual(actual, expected)

    def test_queries_keep_ingestion_delay_and_missing_evidence(self):
        inner = self.template["resources"][0]["properties"]["template"]
        variables = inner["variables"]
        request = (MODEL / "queries/requests.kql").read_text()
        self.assertIn("TimeGenerated between (ago(__WINDOW_START__m) .. ago(__DELAY__m))", request)
        self.assertIn("queryWindowStart", variables["requestTemplate"])
        self.assertIn("ingestionDelayMinutes", variables["requestTemplate"])
        self.assertIn('_ResourceId =~ appId and AppRoleName == role', request)
        self.assertIn('Name == "GET /readyz"', request)
        self.assertIn('Name startswith "POST /stock/"', request)
        signals = {signal["name"]: signal for signal in variables["requestSignals"]}
        self.assertIn("real(null)", signals["server-errors"]["value"])
        self.assertIn("real(null)", signals["latency-p95"]["value"])
        self.assertIn("minimumSamples", signals["sample-coverage"]["value"])
        self.assertIn("1.0, 0.0", signals["sample-coverage"]["value"])

    def test_synthetic_test_is_read_only_and_remains_explicitly_disableable(self):
        inner = self.template["resources"][0]["properties"]["template"]
        webtest = next(item for item in inner["resources"] if item["type"] == "Microsoft.Insights/webtests")
        props = webtest["properties"]
        self.assertIn("syntheticReadEnabled", props["Enabled"])
        self.assertNotIn("condition", webtest, "Disabling must update Enabled, not leave an old test running")
        self.assertEqual(props["Request"]["HttpVerb"], "GET")
        self.assertIn("/stock/SKU-1001", props["Request"]["RequestUrl"])
        self.assertFalse(props["Request"]["FollowRedirects"])
        self.assertEqual(props["ValidationRules"]["ExpectedHttpStatusCode"], 200)
        self.assertTrue(props["ValidationRules"]["SSLCheck"])
        entities = next(item for item in inner["resources"]
                        if item["type"] == "Microsoft.CloudHealth/healthmodels/entities" and "copy" in item)
        groups = json.dumps(entities["properties"]["signalGroups"])
        self.assertIn("'stock-read'", groups)
        self.assertIn("synthetic-read-coverage", groups)
        self.assertIn("Observed == 0, real(null)", groups)


if __name__ == "__main__":
    unittest.main()
