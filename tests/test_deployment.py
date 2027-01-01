import importlib.util
import json
from pathlib import Path
import tempfile
import subprocess
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("lab", ROOT / "scripts/lab.py")
lab = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)


def configuration():
    return {
        "deployment": {
            "subscriptionId": "11111111-1111-1111-1111-111111111111",
            "tenantId": "22222222-2222-2222-2222-222222222222",
            "location": "eastus2", "resourceGroupName": "rg-test-workshop",
            "namePrefix": "lab-test", "environmentName": "test",
            "protectedResourceGroupNames": ["rg-shared-gateway", "rg-shared-monitoring"],
            "protectedClusterNames": ["aks-shared-monitoring"],
        },
        "tags": {"owner": "test"},
        "developerAccess": {"publicIpv4Cidr": "8.8.8.8/32", "principalObjectId": "33333333-3333-3333-3333-333333333333"},
        "network": {
            "vnetAddressPrefix": "10.42.0.0/16", "aksSubnetPrefix": "10.42.0.0/22",
            "apimSubnetPrefix": "10.42.4.0/24", "privateEndpointSubnetPrefix": "10.42.5.0/24",
            "buildSubnetPrefix": "10.42.6.0/24",
            "ingressIpAddress": "10.42.0.20", "serviceCidr": "10.43.0.0/16",
            "podCidr": "10.44.0.0/16",
        },
        "aks": {"adminGroupObjectIds": ["33333333-3333-3333-3333-333333333333"], "kubernetesVersion": "1.34"},
        "sqlAdmin": {"displayName": "admin", "objectId": "33333333-3333-3333-3333-333333333333", "principalType": "User"},
        "healthModel": {"location": "eastus2"},
        "apim": {"publisherName": "Lab", "publisherEmail": "lab@example.com", "backendTransport": "http"},
        "sreAgent": {"name": "lab-sre", "location": "eastus2", "operatorObjectId": "33333333-3333-3333-3333-333333333333", "modelProvider": "MicrosoftFoundry"},
    }


class DeploymentTests(unittest.TestCase):
    def test_full_and_component_deployments_do_not_require_api_auth(self):
        for component in ("all", "sql", "apim"):
            with self.subTest(component=component):
                lab.validate_config(configuration(), component)

    def test_runtime_preflight_does_not_require_a_bearer_token(self):
        with patch.dict(lab.os.environ, {}, clear=True), patch.object(lab, "require_tools") as tools, patch.object(lab, "run") as run:
            lab.runtime_preflight()
            tools.assert_called_once_with("trivy", "kubectl", "kubelogin")
            self.assertFalse(any(call.args[0][0] == "docker" for call in run.call_args_list))

    def test_placeholders_fail_before_subscription_access(self):
        config = configuration()
        config["deployment"]["subscriptionId"] = "<SUBSCRIPTION>"
        with patch.object(lab, "bicep_preflight"), patch.object(lab, "load_config", return_value=config), patch.object(lab, "check_account") as account:
            self.assertEqual(lab.main(["deploy", "--component", "network"]), 1)
            account.assert_not_called()

    def test_only_single_public_developer_ip_allowed(self):
        for value in ("0.0.0.0/0", "8.8.8.0/24", "10.0.0.1/32", "not-a-cidr"):
            config = configuration()
            config["developerAccess"]["publicIpv4Cidr"] = value
            with self.subTest(value=value), self.assertRaises(lab.LabError):
                lab.validate_config(config, "network")

    def test_existing_shared_groups_are_protected(self):
        config = configuration()
        for name in config["deployment"]["protectedResourceGroupNames"]:
            config["deployment"]["resourceGroupName"] = name.upper()
            with self.assertRaisesRegex(lab.LabError, "shared reference"):
                lab.validate_config(config, "context")

    def test_lab_naming_prefix_is_supported_without_allowing_longer_names(self):
        config = configuration()
        config["deployment"]["namePrefix"] = "x" * 21
        lab.validate_config(config, "context")
        config["deployment"]["namePrefix"] = "x" * 22
        with self.assertRaisesRegex(lab.LabError, "namePrefix"):
            lab.validate_config(config, "context")

    def test_unowned_group_cannot_be_modified(self):
        with patch.object(lab, "az_json", side_effect=[True, {"tags": {}}]):
            with self.assertRaisesRegex(lab.LabError, "not owned"):
                lab.check_group(configuration(), create=True)

    def test_protected_resource_lists_reject_invalid_values(self):
        for key in ("protectedResourceGroupNames", "protectedClusterNames"):
            for value in ("not-a-list", [None], [""], ["<RESOURCE_NAME>"]):
                config = configuration()
                config["deployment"][key] = value
                with self.subTest(key=key, value=value), self.assertRaisesRegex(lab.LabError, key):
                    lab.validate_config(config, "context")

    def test_wrong_tenant_is_rejected(self):
        with patch.object(lab, "az_json", return_value={"tenantId": "other", "state": "Enabled"}):
            with self.assertRaisesRegex(lab.LabError, "different tenant"):
                lab.check_account(configuration())

    def test_ip_tagging_is_optional_and_region_checks_are_component_scoped(self):
        config = configuration()
        config["deployment"]["location"] = "westus3"
        for component in ("network", "aks"):
            lab.validate_config(config, component)
            config["network"]["publicIpTag"] = ""
            lab.validate_config(config, component)
        config["network"].update(publicIpTag="ExampleAllocation", publicIpTagAllowedLocations=["centralus"])
        lab.validate_config(config, "sql")
        for component in ("network", "aks", "all"):
            with self.subTest(component=component), self.assertRaisesRegex(lab.LabError, "share the VNet/NAT/AKS region"):
                lab.validate_config(config, component)
        for location in ("centralus", "eastus", "eastus2"):
            config["deployment"]["location"] = location
            config["network"]["publicIpTagAllowedLocations"] = ["centralus", "eastus", "eastus2"]
            lab.validate_config(config)

    def test_invalid_ip_tag_settings_fail_before_azure_access(self):
        settings = [
            {"publicIpTag": None},
            {"publicIpTag": "<ALLOCATION_TAG>"},
            {"publicIpTag": " "},
            {"publicIpTag": "ExampleAllocation"},
            {"publicIpTag": "ExampleAllocation", "publicIpTagAllowedLocations": []},
            {"publicIpTag": "ExampleAllocation", "publicIpTagAllowedLocations": "eastus2"},
            {"publicIpTag": "ExampleAllocation", "publicIpTagAllowedLocations": [None]},
            {"publicIpTag": "ExampleAllocation", "publicIpTagAllowedLocations": ["<REGION>"]},
            {"publicIpTag": "ExampleAllocation", "publicIpTagAllowedLocations": ["centralus"]},
        ]
        for setting in settings:
            for component in ("network", "aks", "all"):
                config = configuration()
                config["network"].update(setting)
                with self.subTest(setting=setting, component=component), patch.object(lab, "bicep_preflight"), patch.object(lab, "load_config", return_value=config), patch.object(lab, "check_account") as account:
                    self.assertEqual(lab.main(["deploy", "--component", component]), 1)
                    account.assert_not_called()

    def test_cleanup_requires_exact_confirmation_before_azure_calls(self):
        with patch.object(lab, "az") as az, patch.object(lab, "check_group") as group:
            with self.assertRaises(lab.LabError):
                lab.destroy(configuration(), "wrong")
            az.assert_not_called()
            group.assert_not_called()

    def test_failed_dependency_not_reused(self):
        with patch.object(lab, "az_json", return_value={"properties": {"provisioningState": "Failed", "outputs": {}}}):
            with self.assertRaisesRegex(lab.LabError, "not Succeeded"):
                lab.outputs(configuration(), "network")

    def test_deploy_sql_only_dispatches_sql(self):
        with patch.object(lab, "bicep_preflight"), patch.object(lab, "load_config", return_value=configuration()), patch.object(lab, "check_account"), patch.object(lab, "check_providers"), patch.object(lab, "check_group"), patch.object(lab, "deploy_component") as deploy:
            self.assertEqual(lab.main(["deploy", "--component", "sql"]), 0)
            self.assertEqual(deploy.call_count, 1)
            self.assertEqual(deploy.call_args.args[2], "sql")

    def test_health_model_requires_explicit_opt_in(self):
        with patch.object(lab, "bicep_preflight"), patch.object(lab, "load_config", return_value=configuration()), patch.object(lab, "check_account") as account:
            self.assertEqual(lab.main(["deploy", "--component", "health-model"]), 1)
            account.assert_not_called()

    def test_supported_bicep_version(self):
        lab.require_version("Bicep CLI version 0.49.2 (hash)", (0, 44, 1), "Bicep")
        with self.assertRaises(lab.LabError):
            lab.require_version("Bicep CLI version 0.43.0", (0, 44, 1), "Bicep")

    def test_private_generated_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "config.json"
            lab.write_private(path, "{}")
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_overlapping_subnets_are_rejected(self):
        config = configuration()
        config["network"]["apimSubnetPrefix"] = "10.42.0.0/24"
        with self.assertRaisesRegex(lab.LabError, "disjoint"):
            lab.validate_config(config, "network")

    def test_make_component_shorthand_does_not_deploy_everything(self):
        result = subprocess.run(["make", "-n", "deploy", "sql"], cwd=ROOT, text=True, capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('--component "sql"', result.stdout)
        self.assertNotIn('--component "all"', result.stdout)

    def test_make_rejects_ambiguous_goals(self):
        for goals in (["deploy", "sql", "aks"], ["deploy", "destroy"], ["sql"], ["deploy-sql", "destroy"]):
            result = subprocess.run(["make", "-n", *goals], cwd=ROOT, text=True, capture_output=True)
            self.assertNotEqual(result.returncode, 0, goals)

    def test_http_smoke_is_executed_not_only_previewed(self):
        with tempfile.TemporaryDirectory() as temporary:
            with patch.object(lab, "lab_directory", return_value=Path(temporary)), patch.object(lab, "outputs", return_value={"endpointUrl": "https://lab.example.test"}), patch.object(lab, "run", return_value="ok") as run:
                lab.runtime_actions(configuration(), ("smoke",), None)
                arguments = run.call_args.args[0]
                self.assertIn("--execute", arguments)
                self.assertIn("https://lab.example.test", arguments)

    def test_health_opt_in_reaches_template(self):
        assignments = {}

        def azure_call(*args):
            if args[:2] == ("bicep", "build-params"):
                return json.dumps({"parametersJson": '{"parameters": {}}', "templateJson": "{}"})
            for arg in args:
                if isinstance(arg, str) and arg.startswith("@"):
                    assignments.update(json.loads(Path(arg[1:]).read_text())["parameters"])
            return "{}"

        with patch.object(lab, "dependencies", return_value={}), patch.object(lab, "parameter_binding", return_value=Path("health-model.bicepparam")), patch.object(lab, "az", side_effect=azure_call):
            lab.deploy_component(configuration(), "lab.bicepparam", "health-model")
        self.assertEqual(assignments["enableHealthModel"], {"value": True})

    def test_deploy_and_what_if_use_one_compiled_parameter_file(self):
        config = configuration()
        deps = {"monitoring": {"workspaceResourceId": "/test/workspace"}}
        for what_if in (False, True):
            def azure_call(*args):
                if args[:2] == ("bicep", "build-params"):
                    return json.dumps({
                        "parametersJson": json.dumps({"parameters": {"config": {"value": config}}}),
                        "templateJson": '{"resources": []}',
                    })
                self.assertEqual(args[:3], ("deployment", "group", "what-if" if what_if else "create"))
                index = args.index("--parameters")
                self.assertEqual(args[index + 2], "--mode")
                path = Path(args[index + 1][1:])
                self.assertEqual(json.loads(path.read_text())["parameters"], {
                    "config": {"value": config}, "dependencies": {"value": deps},
                })
                self.assertEqual(path.stat().st_mode & 0o777, 0o600)
                template = Path(args[args.index("--template-file") + 1])
                self.assertEqual(json.loads(template.read_text()), {"resources": []})
                return "{}"

            with self.subTest(what_if=what_if), patch.object(lab, "dependencies", return_value=deps), patch.object(lab, "parameter_binding", return_value=Path("network.bicepparam")), patch.object(lab, "az", side_effect=azure_call):
                lab.deploy_component(config, "lab.bicepparam", "network", what_if=what_if)

    def test_images_require_committed_source(self):
        with patch.object(lab, "require_tools"), patch.object(lab, "run", return_value=" M services/app.py"):
            with self.assertRaisesRegex(lab.LabError, "Commit source"):
                lab.build_images(configuration(), {})

    def test_isolated_kubeconfig_preserves_expected_cluster_name(self):
        with tempfile.TemporaryDirectory() as temporary:
            kubeconfig = Path(temporary) / "kubeconfig"

            def get_credentials(*args):
                kubeconfig.write_text("test credentials")
                self.assertEqual(args[args.index("--context") + 1], "aks-test")
                self.assertEqual(Path(args[args.index("--file") + 1]), kubeconfig)
                return ""

            with patch.object(lab, "require_tools"), patch.object(lab, "lab_directory", return_value=Path(temporary)), patch.object(lab, "az", side_effect=get_credentials), patch.object(lab, "run"):
                env = lab.cluster_environment(configuration(), {"clusterName": "aks-test"})
            self.assertEqual(env["KUBE_CONTEXT"], "aks-test")
            self.assertEqual(env["KUBECONFIG"], str(kubeconfig))
            self.assertEqual(kubeconfig.stat().st_mode & 0o777, 0o600)

    def test_acr_provisioning_idles_the_new_pool(self):
        compiled = json.dumps({"parametersJson": '{"parameters": {}}', "templateJson": "{}"})
        registry = {"registryName": "testregistry", "buildAgentPoolName": "build"}
        with patch.object(lab, "dependencies", return_value={}), patch.object(lab, "parameter_binding", return_value=Path("acr.bicepparam")), patch.object(lab, "outputs", return_value=registry), patch.object(lab, "az", side_effect=[compiled, "{}", "{}"]) as azure:
            lab.deploy_component(configuration(), "lab.bicepparam", "acr")
        self.assertEqual(azure.call_args.args[:3], ("acr", "agentpool", "update"))
        self.assertEqual(azure.call_args.args[azure.call_args.args.index("--count") + 1], "0")

    def test_unregistered_provider_blocks_deployment(self):
        with patch.object(lab, "az_json", return_value={"registrationState": "NotRegistered"}):
            with self.assertRaisesRegex(lab.LabError, "Register"):
                lab.check_providers(configuration(), "sql")

    def test_render_does_not_mutate_cluster_and_saves_private_manifest(self):
        with tempfile.TemporaryDirectory() as temporary:
            directory = Path(temporary)
            (directory / "images.json").write_text("{}")
            with patch.object(lab, "lab_directory", return_value=directory), patch.object(lab, "outputs", return_value={}), patch.object(lab, "cluster_environment") as cluster, patch.object(lab, "run", return_value='{"kind":"List","items":[]}') as run:
                lab.runtime_actions(configuration(), ("render",), None)
                cluster.assert_not_called()
                self.assertNotIn("--execute", run.call_args.args[0])
                self.assertEqual(json.loads((directory / "runtime.json").read_text())["kind"], "List")
                self.assertEqual((directory / "runtime.json").stat().st_mode & 0o777, 0o600)


if __name__ == "__main__":
    unittest.main()
