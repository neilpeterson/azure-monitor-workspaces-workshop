"""Exercise the interface between deployment outputs and the runtime CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class RuntimeContractTests(unittest.TestCase):
    def test_deployment_output_contract_renders_private_workloads(self):
        config = {"network": {"ingressIpAddress": "10.42.0.20"}}
        state = {
            "network": {"apimSubnetPrefix": "10.42.4.0/24"},
            "aks": {"clusterName": "aks-example"},
            "monitoring": {
                "applicationInsightsConnectionString": "InstrumentationKey=00000000-0000-0000-0000-000000000000",
            },
            "sql": {
                "sqlServerFqdn": "example.database.windows.net",
                "tenantId": "11111111-1111-1111-1111-111111111111",
                "inventoryDatabaseName": "inventory",
                "catalogDatabaseName": "catalog",
                "inventoryIdentityClientId": "22222222-2222-2222-2222-222222222222",
                "catalogIdentityClientId": "33333333-3333-3333-3333-333333333333",
                "sqlPrivateEndpointIp": "10.42.5.10",
            },
            "images": {
                "inventory": "example.azurecr.io/inventory-api@sha256:" + "a" * 64,
                "catalog": "example.azurecr.io/catalog-api@sha256:" + "b" * 64,
            },
        }
        with tempfile.TemporaryDirectory() as directory:
            config_path = Path(directory) / "config.json"
            state_path = Path(directory) / "state.json"
            config_path.write_text(json.dumps(config))
            state_path.write_text(json.dumps(state))
            result = subprocess.run(
                [sys.executable, ROOT / "scripts/runtime.py", "render",
                 "--config", config_path, "--state", state_path],
                cwd=ROOT, text=True, capture_output=True,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        resources = json.loads(result.stdout)["items"]
        deployments = [item for item in resources if item["kind"] == "Deployment"]
        self.assertEqual(len(deployments), 2)
        for deployment in deployments:
            name = deployment["metadata"]["name"].removesuffix("-api")
            container = deployment["spec"]["template"]["spec"]["containers"][0]
            self.assertEqual(container["image"], state["images"][name])
        gateway = next(item for item in resources if item["kind"] == "Gateway")
        self.assertEqual(gateway["spec"]["listeners"][0]["protocol"], "HTTP")
        self.assertNotIn("tls", gateway["spec"]["listeners"][0])


if __name__ == "__main__":
    unittest.main()
