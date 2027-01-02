"""Offline checks of the deployable health graph."""

import json
from pathlib import Path
import shutil
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / "infra" / "health-model"


def resource_list(template):
    """Bicep emits resources as an array or, with newer language features, as an object."""
    resources = template["resources"]
    return list(resources.values()) if isinstance(resources, dict) else resources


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

    def test_graph_matches_agreed_layout(self):
        self.assertEqual(self.children, {
            "root": {"stock-read", "stock-adjustment"},
            "stock-read": {"public-entry", "inventory-api"},
            "stock-adjustment": {"public-entry", "inventory-api", "catalog-api"},
            "public-entry": {"front-door", "apim"},
            "inventory-api": {"aks", "inventory-sql"},
            "catalog-api": {"aks", "catalog-sql"},
        })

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

    def test_workload_state_reflects_what_is_lost(self):
        healthy, degraded, unhealthy = range(3)
        cases = (
            ({}, healthy),
            ({"catalog-sql": unhealthy}, degraded),
            ({"catalog-api": unhealthy}, degraded),
            ({"catalog-api": degraded}, healthy),
            ({"stock-adjustment": unhealthy}, degraded),
            ({"inventory-api": degraded}, degraded),
            ({"aks": unhealthy}, unhealthy),
            ({"inventory-sql": unhealthy}, unhealthy),
            ({"front-door": unhealthy}, unhealthy),
            ({"stock-read": unhealthy}, unhealthy),
        )
        for failed, expected in cases:
            with self.subTest(failed=failed):
                self.assertEqual(self.state("root", failed), expected)

    def test_shared_outage_marks_both_operations_unhealthy(self):
        for failed in ("front-door", "apim", "public-entry", "aks", "inventory-api", "inventory-sql"):
            for operation in ("stock-read", "stock-adjustment"):
                with self.subTest(failed=failed, operation=operation):
                    self.assertEqual(self.state(operation, {failed: 2}), 2)

    def test_catalog_outage_leaves_lookups_healthy(self):
        for failed in ("catalog-api", "catalog-sql"):
            with self.subTest(failed=failed):
                self.assertEqual(self.state("stock-read", {failed: 2}), 0)
                self.assertEqual(self.state("stock-adjustment", {failed: 2}), 2)

    def test_graph_has_no_missing_or_disconnected_entities(self):
        names = [entity["name"] for entity in self.graph["entities"]]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual({"root", *names}, self.dependencies("root"))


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
        health = next(item for item in resource_list(template) if item["name"] == "workshop-health-model")
        params = health["properties"]["parameters"]
        self.assertEqual(set(params["dependencies"]["value"]), {"monitoring", "aks", "sql", "afd", "apim"})
        self.assertIn("healthModel", template["outputs"]["result"]["value"])

    def test_root_uses_worst_operation_and_entities_take_impact_from_graph(self):
        inner = self.template["resources"]["model"]["properties"]["template"]
        entities = [item for item in resource_list(inner)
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
        for rules in ("capacityRules", "dtuRules"):
            self.assertIn("neverUnhealthy", variables[rules]["unhealthyRule"], "High load alone is not an outage")
        self.assertEqual(variables["neverUnhealthy"], {"operator": "GreaterThan", "threshold": 100})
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
        self.assertIn('Name startswith "POST /stock/"', request)
        self.assertIn("real(null)", variables["errorPercent"])
        self.assertIn("real(null)", variables["latencyP95"])
        self.assertIn("minimumSamples", variables["errorPercent"])

    def test_live_tests_change_no_stock_and_remain_explicitly_disableable(self):
        inner = self.template["resources"]["model"]["properties"]["template"]
        webtest = next(item for item in resource_list(inner) if item["type"] == "Microsoft.Insights/webtests")
        props = webtest["properties"]
        self.assertIn("syntheticTestsEnabled", props["Enabled"])
        self.assertNotIn("condition", webtest, "Disabling must update Enabled, not leave an old test running")
        self.assertFalse(props["Request"]["FollowRedirects"])
        self.assertTrue(props["ValidationRules"]["SSLCheck"])
        read, adjust = inner["variables"]["liveTests"]
        self.assertEqual((read["verb"], read["path"], read["expectedStatus"]), ("GET", "/stock/SKU-1001", 200))
        self.assertEqual((adjust["verb"], adjust["expectedStatus"]), ("POST", 409))
        self.assertIn('"delta":-1000000', adjust["body"])
        for entity in ("stock-read", "stock-adjustment"):
            signals = json.dumps(inner["variables"]["logSignals"][entity])
            self.assertIn("syntheticTestsEnabled", signals)
            self.assertIn("live-test-errors", signals)

    def test_each_operation_measures_only_its_own_requests(self):
        """Failed adjustments on any other entity would bypass the Limited impact."""
        inner = self.template["resources"]["model"]["properties"]["template"]
        signals = inner["variables"]["logSignals"]
        for operation, entity in (("'adjustment'", "stock-adjustment"), ("'read'", "stock-read")):
            using = {name for name, value in signals.items() if operation in json.dumps(value)}
            self.assertEqual(using, {entity})


if __name__ == "__main__":
    unittest.main()
