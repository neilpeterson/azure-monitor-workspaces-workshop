"""Offline checks of the deployable health graph."""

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
        cls.impacts = {item["name"]: item.get("impact", "Standard") for item in cls.graph["entities"]}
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

    def state(self, entity, failed):
        """Worst-of rollup, where Limited impact lowers each propagated state by one level."""
        level = failed.get(entity, 0)
        for child in self.children.get(entity, ()):
            level = max(level, self.propagated(child, failed))
        return level

    def propagated(self, entity, failed):
        level = self.state(entity, failed)
        return max(0, level - 1) if self.impacts[entity] == "Limited" else level

    def test_only_adjustments_have_limited_impact(self):
        limited = {name for name, impact in self.impacts.items() if impact != "Standard"}
        self.assertEqual(limited, {"stock-adjustment"})

    def test_workload_state_reflects_which_operation_is_lost(self):
        healthy, degraded, unhealthy = range(3)
        cases = (
            ({}, healthy),
            ({"catalog-sql": unhealthy}, degraded),
            ({"catalog-api": unhealthy}, degraded),
            ({"catalog-api": degraded}, healthy),
            ({"inventory-api": degraded}, degraded),
            ({"inventory-sql": unhealthy}, unhealthy),
            ({"stock-read": unhealthy}, unhealthy),
        )
        for failed, expected in cases:
            with self.subTest(failed=failed):
                root = max(self.propagated(name, failed) for name in ("stock-read", "stock-adjustment"))
                self.assertEqual(root, expected)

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

    def test_composed_deployment_enables_model_and_wires_all_dependencies(self):
        result = subprocess.run(
            ["az", "bicep", "build", "--file", str(ROOT / "infra/main.bicep"), "--stdout"],
            text=True, capture_output=True, check=True,
        )
        template = json.loads(result.stdout)
        resources = template["resources"]
        if isinstance(resources, dict):
            resources = resources.values()
        health = next(item for item in resources if item["name"] == "workshop-health-model")
        params = health["properties"]["parameters"]
        self.assertEqual(set(params["dependencies"]["value"]), {"monitoring", "aks", "sql", "afd", "apim"})
        self.assertIn("healthModel", template["outputs"]["result"]["value"])

    def test_root_uses_worst_operation_and_entities_take_impact_from_graph(self):
        inner = self.template["resources"]["model"]["properties"]["template"]
        entities = [item for item in inner["resources"]
                    if item["type"] == "Microsoft.CloudHealth/healthmodels/entities"]
        root = next(item for item in entities if "copy" not in item)
        strategy = root["properties"]["signalGroups"]["dependencies"]
        self.assertEqual(strategy, {"aggregationType": "WorstOf", "ignoreUnknown": False})
        children = next(item for item in entities if "copy" in item)
        self.assertIn("'impact'", children["properties"]["impact"])
        self.assertIn("'Standard'", children["properties"]["impact"])

    def test_capacity_and_pod_signals(self):
        inner = self.template["resources"]["model"]["properties"]["template"]
        variables = inner["variables"]
        metrics = json.dumps(variables["metricSignals"])
        # Front Door 5XX mixes operations, so it must not override the Limited impact of adjustments.
        self.assertNotIn("5XX", metrics)
        self.assertIn("'CpuPercent_Gateway', 'Capacity'", metrics)
        self.assertIn("PT30M", metrics)
        self.assertEqual(variables["metricDefaults"]["aggregationType"], "Average")
        self.assertIn("dtu_consumption_percent", json.dumps(variables["databaseSignals"]))
        self.assertEqual(variables["podRules"]["unhealthyRule"], {"operator": "LessThan", "threshold": 1})
        self.assertIn("minimumRunningPods", variables["podRules"]["degradedRule"]["threshold"])
        pods = (MODEL / "queries/pods.kql").read_text()
        self.assertIn("where TimeGenerated == lastSeen", pods)
        self.assertIn("where Rows > 0", pods, "Missing inventory must be Unknown, not zero pods")

    def test_queries_keep_ingestion_delay_and_missing_evidence(self):
        inner = self.template["resources"]["model"]["properties"]["template"]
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
        inner = self.template["resources"]["model"]["properties"]["template"]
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
