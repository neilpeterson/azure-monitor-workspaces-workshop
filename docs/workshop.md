# Staging workshop walkthrough

The repository supplies deployment code, not a claim that the lab has passed live
acceptance. Fill local parameters, review the source-level controls, and run this
walkthrough on `staging` before promoting anything to `main`.

## Before deploying

Use a new dedicated resource group. The tool refuses the shared reference resource
groups in `AGENTS.md`, and refuses to adopt an existing group without matching
workshop/environment ownership tags. Do not add those tags to a shared group to
bypass the check.

Required tools are Azure CLI 2.86+, Bicep 0.44.1+, Python 3.12+, Make, Docker with
an active daemon, Trivy, kubectl, and kubelogin. Install the service requirements in an
isolated virtual environment, plus ODBC Driver 18 for SQL Server for real SQL
bootstrap. The deployment identity needs resource deployment,
managed identity, and scoped role-assignment permissions. SQL bootstrap requires
the configured Entra SQL administrator, not merely Azure resource Contributor.

Check regional AKS versions/VM quota, APIM Developer availability, AFD/WAF costs,
ACR Premium, SQL, and SRE Agent availability before starting. APIM can take a long
time to provision; don't delete/recreate it because its operation is still running.
SRE Agent can incur baseline charges with no agent logic configured.

```bash
git switch staging
python3.12 -m venv .venv
.venv/bin/python -m pip install -r services/requirements-dev.txt \
  -r services/catalog/requirements.txt -r services/inventory/requirements.txt
az login --tenant <TENANT_ID>
cp infra/parameters/lab.example.bicepparam infra/parameters/msft-lab.bicepparam
# Edit msft-lab.bicepparam. It is deliberately ignored by Git.
make plan
make check
```

Do not overwrite an existing lab parameter file with the copy command. Replace all
relevant placeholders, including an Entra group for AKS administrators and a
single explicit public developer `/32`. The group, subscription and tenant are
selected from the resolved configuration, never the Azure CLI's default account.
The budget fields document your spending limit; they do not create a billing cap.

## Register client authentication

Use a single-tenant Entra API registration with a delegated scope such as
`inventory.access`, and a separate public-client registration permitted to request
that scope. Enable the appropriate public-client/device-code flow, grant consent,
and restrict access to intended users/groups. Never create a client secret just
to run a personal-user lab.

Set the actual token audience in `auth.apiAudience`, the scope **name** in
`auth.delegatedScope`, and the public client application ID in
`auth.publicClientAppId`. For a v2 token the audience is normally the API's client
ID; verify your token contract rather than assuming an Application ID URI is the
audience. Configure the API to issue v2 access tokens when using the v2 issuer.
APIM checks issuer, tenant, audience, expiration, and scope.

Obtain a delegated access token for that API using your approved interactive
OAuth client. Supply it through `LAB_BEARER_TOKEN` using a secure prompt or your
approved credential tooling, never a
parameter file, Make command-line variable, shell command history, or Git.
An ARM token or a GitHub/Azure DevOps PAT is not an API access token.
The explicit `auth.allowedUserObjectIds` list restricts accepted users. Full
deployment requires a token for its smoke check; if the token expires during a
long APIM deployment, acquire a new one and rerun `make smoke`.

## Deploy or resume

```bash
make deploy PARAMS=infra/parameters/msft-lab.bicepparam
```

Full deployment provisions infrastructure, publishes two immutable image
references, initializes SQL with the administrator identity, applies workloads,
and checks the request path. It excludes the deferred health model and HTTPS
follow-up. Missing tools or unresolved environment fields must fail preflight,
not silently select insecure defaults.
Images are scanned locally with Trivy before publication; HIGH/CRITICAL findings
stop the pipeline. Reused images are rescanned against the current vulnerability
database. Remediate findings in a new source commit rather than bypassing the gate.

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

Use `make smoke` with a valid short-lived delegated token after deployment.
Confirm stock reads, stock adjustments, and SQL-backed readiness work. Verify the
gateway has a private address only and Catalog has no public entry point.

Run negative checks from an appropriate test host:

- Direct APIM access with a forged matching FDID must be rejected by network rules.
- Requests through another AFD profile must fail the exact FDID check.
- Missing/expired/wrong-audience tokens must be rejected for business operations.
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
