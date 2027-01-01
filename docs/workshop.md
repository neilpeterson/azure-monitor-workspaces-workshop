# Staging workshop walkthrough

The repository supplies deployment code, not a claim that the lab has passed live
acceptance. Fill local parameters, review the source-level controls, and run this
walkthrough on `staging` before promoting anything to `main`.

## Before deploying

Use a new dedicated resource group. The tool refuses the shared reference resource
groups configured in local parameters, and refuses to adopt an existing group without matching
workshop/environment ownership tags. Do not add those tags to a shared group to
bypass the check.

Required tools are Azure CLI 2.86+, Bicep 0.44.1+, Python 3.12+, Make,
Trivy, kubectl, and kubelogin. No local Docker is required. Install the service requirements in an
isolated virtual environment, plus ODBC Driver 18 for SQL Server for real SQL
bootstrap. The deployment identity needs resource deployment,
managed identity, and scoped role-assignment permissions. SQL bootstrap requires
the configured Entra SQL administrator, not merely Azure resource Contributor.

Check regional AKS versions/VM quota, selected APIM SKU availability, AFD/WAF costs,
ACR Premium/Tasks availability and quota, SQL, and SRE Agent availability
before starting. With private networking, the managed build pool is a preview
feature supported in Central US.
APIM can take a long
time to provision; don't delete/recreate it because its operation is still running.
SRE Agent can incur baseline charges with no agent logic configured.
Build-pool compute is billed while allocated, and its NAT gateway/public IP have
ongoing costs even when the pool is scaled to zero.
In private mode APIM shares that explicit outbound NAT; every custom subnet disables default outbound
access to comply with the subscription's network policy.

```bash
git switch staging
python3.12 -m venv .venv
.venv/bin/python -m pip install -r services/requirements-dev.txt \
  -r services/catalog/requirements.txt -r services/inventory/requirements.txt
az login --tenant <TENANT_ID>
cp infra/parameters/lab.example.bicepparam infra/parameters/local.bicepparam
# Edit local.bicepparam. It is deliberately ignored by Git.
make plan
make check
```

Do not overwrite an existing lab parameter file with the copy command. Replace all
relevant placeholders, including an Entra group for AKS administrators and a
single explicit public developer `/32`. The group, subscription and tenant are
selected from the resolved configuration, never the Azure CLI's default account.
Set `deployment.protectedResourceGroupNames` and `deployment.protectedClusterNames`
to existing shared resources that deployment must never modify. Keep those names,
all real identifiers, and developer details only in ignored local configuration;
tracked documentation uses placeholders. Environment parameter files under
`infra/parameters/` are ignored except the shared base and placeholder example.

The deployment host must have stable egress matching that `/32` for ACR, SQL,
and the AKS API. A general IP-check website can show a different address from
service-specific proxies. Confirm the service-observed address; rotating proxy
egress cannot be made reliable with a single-IP rule. Use an approved stable
deployment path instead of expanding firewalls to arbitrary ranges.

## Public networking option

For the simplified lab, follow the [README public-mode quickstart](../README.md#choose-the-networking-mode).
Use `public.example.bicepparam` as the starting point for a separate ignored file,
a new resource group, and a new name prefix. Set
`config.network.privateNetworkingEnabled: false` and `config.apim.skuName: 'Developer'`.
Do not change the existing private lab's file. Pass the new file explicitly as
`PARAMS=infra/parameters/public.local.bicepparam` to every Make command below.

APIM has no VNet injection. Its [dedicated public IPs](https://learn.microsoft.com/azure/api-management/api-management-howto-ip-addresses)
are used by the public AKS gateway's source rules; v2 APIM tiers do not provide
the deterministic outbound IPs required by this mode. The gateway and AKS egress
each have an allocated static public IP. SQL allows AKS egress and the developer
IP, without the all-Azure-services rule. SQL still uses TLS, Entra workload
identity, and per-database grants. ACR is public but authenticated; builds use
hosted ACR Tasks without an agent pool. AKS manages its node network, and pod
isolation still separates the two services.

This removes all custom private endpoints, DNS, VNet injection, NAT, and build
subnets. It does **not** remove AKS's underlying networking. CIDRs and reserved
private IP fields inherited from the base are unused except pod/service CIDRs
and the cluster DNS service IP. Private networking remains the default.
The launcher records the networking mode on the resource group and rejects
changing it; incremental deployment is not a private-to-public migration.

Public APIM's FDID header policy is spoofable without source-network protection.
Public APIM-to-AKS HTTP is unencrypted. Both are explicit disposable-lab
tradeoffs, not production security. No Azure deployment of public mode has been
validated yet; verify the checks below before calling it a working live lab.

## Temporary anonymous API access

Caller authentication is deferred for this lab. No API app registration,
subscription key, or bearer token is required by deployment, smoke checks, or
traffic generation. The tooling does not send caller credentials.

Anyone who can reach the public Front Door endpoint can read stock and submit
adjustments. Use disposable lab data only. In private mode, network restrictions
and the exact FDID check protect direct APIM access, but do not authenticate
callers through AFD. Public mode retains only the spoofable FDID header policy.
Business operations share an approximate per-API limit of 60 requests per minute;
the exact health-probe operation is excluded so traffic cannot consume its quota.
Other callers can consume this shared quota; rate limiting is not access control.

Azure deployment, AKS administration, SQL, workload identities, monitoring, and
SRE Agent access still use Entra. Restoring API caller authentication is an
explicit follow-up in `TASKS.md` before any non-lab use or sensitive data.

## Health-model exercise

Full deployment includes the health model after successful API smoke checks.
Follow [health-model configuration](health-model.md) to set its region and signal
settings. To update just the model and then generate exercise traffic:

```powershell
make deploy-health-model PARAMS=infra/parameters/local.bicepparam ENABLE_HEALTH_MODEL=1
make traffic PARAMS=infra/parameters/local.bicepparam DURATION=900 INTERVAL=5
```

In another terminal, run `make health-check` after a full observation/ingestion
window. Use `make fault SERVICE=catalog ERROR_RATE=1` for a partial outage,
then `make health-check EXPECTED_STATE=Degraded` after signals catch up. Confirm
reads still succeed while adjustments fail; reset with `make reset` and keep
traffic running until `make health-check` succeeds again. Failed compensation
requires inspecting stock before restarting traffic.

The new Standard availability test checks public reads continuously, not writes.
Both operations still need sufficient request evidence during the exercise.
Annotations mark successful fault configuration and reset; missing/stale evidence
can fail a health check even when the root shows the expected state. Model
signals and Standard test executions cost extra. Omitting the component-only
flag does not delete resources; separately disable/delete its web test during
model-only cleanup. A later full deployment recreates the model/test.

## Deploy or resume

```bash
make deploy PARAMS=infra/parameters/local.bicepparam
```

Full deployment provisions infrastructure, publishes two immutable image
references, initializes SQL with the administrator identity, applies workloads,
and checks the request path, then deploys the health model and read-availability
test. Set `healthModel.location` and register `Microsoft.CloudHealth` before
deployment. HTTPS for private ingress remains deferred.
Missing tools or unresolved environment fields must fail preflight,
not silently select insecure defaults.

With private networking, set `config.apim.skuName` to `Developer` or `PremiumV2` in local parameters.
Developer keeps the public HTTPS origin restricted by the Front Door NSG rule.
Premium v2 uses a dedicated APIM-delegated subnet (minimum /27, default /24) and
internal VNet injection. The launcher first creates the Front Door profile,
then APIM, then the private HTTPS origin/route. It approves only a unique APIM
connection request bearing this lab's Front Door marker, waits for Front Door
to report approval, and disables/verifies APIM public network access before
starting image/bootstrap/workload stages. The deployment identity needs
`Microsoft.ApiManagement/service/privateEndpointConnections/write` and APIM
service update permissions. Unrelated, ambiguous, or rejected requests are not
automatically approved. Failures stop deployment; rerun after inspecting the cause.

Initial Premium v2 bootstrap keeps **internal** VNet injection throughout;
its public-network-access flag is disabled after Private Link approval because
Azure requires the connection first. Reruns preserve an already-disabled flag.
Front Door owns the managed private endpoint; do not add a separate private
endpoint or private DNS zone in the lab VNet for this path.

Changing between these topologies requires a fresh lab; it is not an in-place
SKU/subnet migration. Premium v2 APIM names have a `-v2` suffix so a deleted
Developer instance's soft-delete reservation does not block the first v2 build.
Recreating the same APIM name can still require purging the deleted lab instance
or waiting for its 48-hour retention period. The launcher never purges it for you.
Premium v2 is listed in Central US, East US, and East US 2; check current capacity.
The shared example retains Developer to avoid silently selecting the higher cost.

The composed ARM what-if previews final resource configuration; it does not run
Private Link approval or public-access lockdown. Use `make deploy` for end-to-end
orchestration, not a direct deployment of the composed Bicep template.

In private mode, images build and push in Azure using `az acr build --agent-pool build`. Only
committed `services/` sources are uploaded, not local ignored files or lab
parameters. The pool uses a dedicated VNet subnet/private registry endpoint,
not a broader public registry allowlist. Its outbound-only NAT supports base
image and package downloads; this is managed ACR compute, not internal CI setup.
The launcher needs ACR Tasks permissions as well as registry access; the ACR
module grants the configured developer scoped Tasks Contributor and AcrPush.
Public mode uses the same committed source export, build, scan, and immutable
digest pipeline, but omits `--agent-pool` and all agent-pool management calls.

After push, local Trivy scans the exact registry digests using
`--image-src remote`; no Docker login, daemon, pull, or push is used locally.
Short-lived registry credentials go to Trivy through stdin and a temporary,
isolated registry config that is removed afterward. HIGH/CRITICAL findings or
scan errors stop the pipeline before SQL bootstrap/workload deployment.
Reports are saved in the ignored `.lab/<environment-id>/<service>-scan.txt`.
Unscanned/failed images can exist in the private registry, but new runtime image
references are saved only after both scans pass. Reused images are rescanned
against the current vulnerability database. Fix findings in a new source commit
rather than bypassing the gate.

Both services use Python 3.12 on Alpine 3.25, update OS packages during the build,
and install Microsoft's signature-verified ODBC Driver 18 package. Temporary
download tools and native Python build dependencies are removed from the runtime
image. The HIGH/CRITICAL gate applies to the complete resulting image, not just
the base image.

In private mode, ACR requires one instance when provisioning the build pool; `deploy-acr` then
scales it to zero. Image builds scale it to one only for new builds and return it
to zero on success or handled failure. Do not run builds concurrently. After an
abrupt process termination, inspect active ACR runs before manually scaling the
pool down with `az acr agentpool update --registry <registry> --name build
--count 0 --subscription <subscription>`. A nonzero pool blocks a new build rather
than interrupting existing work.
For an older lab, redeploy `network` and `acr` before running `make images`.

Independent updates use the same environment source:

```bash
make deploy-network
make deploy-acr
make deploy-aks
make deploy-sql
make deploy-afd
make deploy-apim
make deploy-sre-agent
# Equivalent selection:
make deploy sql
```

Component commands require their recorded dependency deployments to exist and be
successful. They do not redeploy everything implicitly. Shared defaults come
from `base.bicepparam`; environment overrides replace/merge them with `extends`
and `base`; generated leaf files bind that same configuration to each component.
After infrastructure and `make images`, use `make render` to inspect the complete
Kubernetes manifest list in the reported ignored `.lab/.../runtime.json` file.
`make apps` applies those generated resources with an isolated kubeconfig; it
does not change your normal kubectl context.

Use `make what-if COMPONENT=sql` against an existing lab to inspect a component
update using its recorded dependency outputs. `make what-if` uses the composed
infrastructure template and needs an existing owned resource group, but can
preview new component resources without recorded dependency deployments. Neither
command simulates image publication, SQL bootstrap, or Kubernetes rollout.

On interruption, inspect the named `workshop-<component>` Azure deployment before
rerunning. Retry the failed component, then the later stages. SQL bootstrap must
not erase existing inventory/adjustment history. Image tags represent source
commits; rebuild from a new commit when source changes.

## Acceptance checks

Use `make smoke` without a token after deployment.
Confirm stock reads, stock adjustments, and SQL-backed readiness work. Verify the
gateway has the configured private address (private mode) or allocated public
address restricted to APIM `/32`s (public mode). Catalog has no public entry point.

Run negative checks from an appropriate test host:

- Private mode: direct APIM access with a forged matching FDID must be rejected by network rules.
- Public mode: direct AKS gateway access from outside APIM must be rejected.
  Direct APIM calls with missing/wrong FDID must fail; a matching forged header
  is an acknowledged bypass, not a successful isolation check.
- Public mode: SQL must contain only the developer and AKS outbound IP firewall
  rules, with no `0.0.0.0` rule. Confirm workload SQL connectivity and negative
  access from another source. ACR anonymous pulls must still fail.
- Requests through another AFD profile must fail the exact FDID check.
- Token-free stock reads/adjustments must succeed through the intended AFD endpoint;
  caller rejection checks are deferred until authentication is restored.
- Off-allowlist developer access and cross-database workload access must fail.
- Each service emits its own request/dependency telemetry without bearer tokens
  or full request bodies.

Resource provisioning success does not establish any of these application-level
or security results. Record outcomes separately in `TASKS.md`.

## Fault and recovery exercises

Use only the isolated workshop namespace/context. Probes intentionally ignore
application fault injection.

```bash
make traffic
make fault SERVICE=catalog ERROR_RATE=1
make smoke
make reset
make fault SERVICE=catalog LATENCY_MS=3000
make reset
make fault SERVICE=inventory ERROR_RATE=1
make reset
```

During a Catalog failure, stock reads should remain available, while adjustments
fail with 503. Inventory's own database readiness remains healthy. During an
Inventory fault, business operations fail even if probes pass. Recovery must
restore the healthy path and be allowed time to appear in telemetry.

Exercise SQL connectivity failure only using a narrowly scoped, reversible
workshop network-policy change, never by changing shared SQL firewall rules or
revoking arbitrary identities. Unlike application error injection, loss of a
service's own database should affect its readiness. Save the original policy,
restore it after the experiment, and verify readiness and data integrity.

The later model exercises, windows, thresholds, and missing-data behavior are
documented in `health-model.md`. Do not deploy the health model before the
running-app milestone is reviewed.

## SRE Agent boundary

The agent component provisions only its Azure resource, required identities,
and scoped operator access. Optional agent logging is deliberately omitted:
the documented connection-string integration does not establish compatibility
with the lab's Entra-only shared Application Insights ingestion. It must not weaken
that control. Do not configure
repository/log connectors, custom agent instructions, scheduled triggers,
incident responders, or remediation privileges in this phase. Verify resource
provisioning and permissions without starting a chat/investigation.
The verified model-provider identifiers are `MicrosoftFoundry` and `Anthropic`;
availability and data handling depend on region/subscription. No model is pinned.

## Cleanup

```bash
make destroy CONFIRM=<exact-workshop-resource-group>
```

This permanently removes the workshop resource group and its SQL data. It checks
explicit subscription/tenant, exact confirmation, and ownership before deletion.
Entra app registrations and existing administrator groups are external
prerequisites and are not deleted. Inspect soft-delete retention, outstanding
billing, and any manually added resources afterward. Never target shared
reference resources.
