# Azure Monitor health-model workshop: project plan

## Status and review boundary

### Optional public-networking branch

`feature/optional-private-networking` adds a simpler deployment-time mode;
the private-network implementation remains the default. This is a new isolated
environment, not a migration of an existing lab.

- [x] Add `config.network.privateNetworkingEnabled` and a public parameter example.
- [x] Omit custom VNet, private endpoints/DNS, NAT, and private build pool in public mode.
- [x] Use APIM Developer without VNet injection; retain the FDID header policy
  with its documented spoofing limitation.
- [x] Restrict public AKS ingress to APIM IPs and public SQL to AKS outbound/developer IPs.
- [x] Preserve workload identities, pod isolation, scan gates, and health-model deployment.
- [ ] Deploy a fresh public lab; verify image builds, API reads/writes, SQL
  connectivity, APIM-only AKS ingress, denied off-allowlist SQL access, and model signals.

### Previous handoff

**Implementation is integrated on `staging` for user testing, not merged to
`main`. The previous Developer-mode lab passed public end-to-end reads and
compensated adjustments. Premium v2 / Private Link is now selected for a fresh
local-lab deployment; live validation of that topology is still pending.**

This plan is based on the original specification (since removed), `AGENTS.md`, the README, application
code, Dockerfiles, and SQL deployment files. "Health Modules" in the specification
is interpreted as **Azure Monitor health models**. The requested `infa` directory
is interpreted as the existing `infra/` directory.

Repository setup was performed before creating this file:

- Initialized Git and configured `upstream` for the source repository.
- Based `plan/workshop-tasks` on `upstream/main`, which contained only `.gitignore`.
- Preserved the existing local application and infrastructure files, and brought
  in the upstream `.gitignore`. No commit, push, or Azure change was made.

Checked implementation items below indicate source delivered and locally checked,
not live Azure acceptance. Unchecked live checks are intentionally still open.

### Staging handoff

- Feature branches cover core infrastructure, gateways/SRE, observability,
  workloads, orchestration, and integration. All merge into `staging`; `main`
  remains the original baseline.
- `make check` compiles the Bicep modules and inherited parameter bindings and
  runs service, runtime, deployment, and two-tier smoke tests locally.
- Start user testing with [docs/workshop.md](docs/workshop.md). Populate the ignored
  lab file, provide the required infrastructure identity configuration and tools, review
  costs and controls, then deploy only a new isolated resource group.
- Remaining live acceptance includes negative-access checks, trace correlation,
  fault recovery, and cleanup. Provisioning and workload evidence is recorded
  below. ACR Tasks/Trivy/ODBC tooling and actual environment parameters remain
  prerequisites, not simulated results.
- Complete organizational control applicability remains unverified; see
  [docs/controls.md](docs/controls.md). No SFI certification is claimed.
- Full `make deploy` includes the health model after application smoke checks.
  Component-only deployment remains available. HTTPS and API caller
  authentication remain deferred.

### Initial live deployment evidence (2026-12-31)

- Monitoring, network, ACR, AKS, SQL, Front Door, APIM, and resource-only SRE Agent
  provisioning succeeded.
- Both AKS nodes report Ready and the `approuting-istio` GatewayClass is accepted,
  verified through authenticated `az aks command invoke`. AKS owns the additional
  `rg-<cluster-name>-nodes` managed resource group.
- Fixed CLI parameter-file composition, subnet outbound policy compliance,
  invalid/duplicate NSG rules, build-pool creation capacity, AKS node-group naming,
  SRE action/model fields, Dockerfile path resolution, and SQL principal-rename
  syntax discovered during the live attempt.
- **First attempt blocked:** this execution environment presented changing egress
  addresses to Azure data-plane services. Narrow ACR/SQL developer rules reject
  those connections; direct kubectl access times out. Temporary per-service
  overrides did not solve rotating egress and were removed. Original developer
  rules were restored; no broad firewall access or policy exemption was added.
- At that point, images had not passed a live build/scan cycle, database bootstrap was incomplete
  (Catalog schema/seed may already have existed), and application pods/end-to-end
  API checks were not complete. The build pool was returned to zero after attempts.
  The public Front Door `/stock` check returned HTTP 500 after APIM provisioned;
  this is not a validated running API.
- Deployment requires approved stable service-facing egress matching the
  developer `/32`. Source-level tests are not a substitute for the remaining
  application and network acceptance checks.

### Image remediation and workload validation (2026-12-31)

- The Debian image failed the HIGH/CRITICAL gate after Trivy successfully
  downloaded its database. Updated both Dockerfiles to Alpine 3.25 with current
  OS packages and signature-verified Microsoft ODBC 18; no CVE exclusions or
  severity-policy changes were added.
- `make images` built both `linux/amd64` images from commit `4a0d057` in the private
  ACR Tasks pool. Both full-image scans reported zero HIGH/CRITICAL findings;
  immutable digest references were saved and the pool returned to zero.
- `make bootstrap` initialized both databases successfully without changing the
  developer firewall rules.
- Fixed the Azure CLI kubeconfig cluster/context naming mismatch and supplied
  the managed gateway's supported `RuntimeDefault` seccomp customization without
  weakening restricted Pod Security.
- `make apps` succeeded: both API deployments have two ready replicas; the
  gateway is programmed at its private address and the HTTPRoute is accepted.
  Stock reads and compensated adjustments passed inside AKS, exercising both
  API tiers, workload identities, native ODBC, and SQL.
- Initial public smoke validation returned HTTP 504 during an Azure-reported
  APIM `Unavailable` / `Upgrading` platform outage. Resource Health returned to
  `Available` at the 22:47 UTC check, without firewall changes.
- After recovery, `make smoke` passed through Front Door and APIM: stock list
  and item reads returned HTTP 200, receive/compensating adjustments returned
  HTTP 201, and stock was restored. The public request path is now validated;
  broader negative-access, telemetry-correlation, fault, and cleanup checks remain
  open below.

The review update records D2-D8 below, adds a shared placeholder parameter file
and ignored `local.bicepparam`, and revises compliance and deployment access.
No resources, credentials, real environment values, commits, or pushes are added.

Subsequent decisions accept private HTTP for D10, defer HTTPS to a follow-up,
require a simple complete README architecture diagram, and add Azure SRE Agent
resource deployment only (no agent logic or workload integrations).

## Existing baseline

| Area | What exists | What remains |
| --- | --- | --- |
| Application | Python/FastAPI Inventory and Catalog APIs; separate Dockerfiles; shared SQL and telemetry helpers; service tests | Deployment integration and focused changes required by security or telemetry requirements |
| Data | One Azure SQL server, two databases, separate workload identities and federated credentials | Private networking, bootstrap execution path, least-privilege runtime permissions |
| Health behavior | `/healthz`, database-aware `/readyz`, configurable latency/error injection | Kubernetes probes, repeatable experiments, model signals and rollup |
| Telemetry | Optional Azure Monitor OpenTelemetry export and distinct service names | Monitoring resources, diagnostics, trace verification, health model |
| Delivery | SQL Bicep and access-grant script | Other infrastructure, Kubernetes manifests, Makefile, validation, workshop instructions |

Preserve the application's actual dependency graph rather than replacing it with
an inaccurate strictly serial chain:

```text
Client -> Front Door -> APIM -> Inventory API -> Inventory SQL database
                                   |
                                   +-> Catalog API -> Catalog SQL database
                                       (stock adjustments only)
```

Stock reads do not call Catalog. Catalog failure must continue to block stock
adjustments with `503` while stock reads and Inventory readiness remain healthy
when Inventory SQL is available. Each API must remain a separate image and pod.

## Decision register

Accepted decisions are requirements. Open decisions block only the affected work;
recommendations are not approval to change the architecture.

| ID | Status / topic | Decision or proposed direction |
| --- | --- | --- |
| D1 | UPDATED/ACCEPTED: APIM SKU/topology | Parameterize `config.apim.skuName`: retain Developer/external VNet with AFD service-tag NSG and FDID policy; use PremiumV2/internal VNet injection with AFD Premium Private Link for the new local lab. Automatically approve only the lab's connection and disable public APIM network access. Retain FDID in both modes. Fresh deployment, not an in-place conversion. |
| D2 | ACCEPTED: resource scope | Create a new isolated environment. Do not modify or delete the existing resources referenced in `AGENTS.md`. |
| D3 | ACCEPTED: environment values | Keep shared placeholders in `infra/parameters/base.bicepparam`; put lab overrides in ignored `infra/parameters/local.bicepparam`. Subscription, tenant, region, resource group, prefix, owner, and identity values remain placeholders until supplied. |
| D4 | ACCEPTED: compliance scope | Read the full applicable SFI/S360 control catalog through authorized Agency/EngHub tools and review Bicep against it. No live S360 posture queries, continuous checking, or compliance-scanner integration. Record source-level coverage, gaps, and exceptions; do not claim runtime certification. |
| D5 | ACCEPTED: development access | Deploy from the development system with its explicit public IP allowlisted where needed. Internal CI/build agents and their network setup are out of scope. See D9 for consequences. |
| D6 | ACCEPTED: identity/domain scope | No custom domain, client certificates, or user-managed certificates. Infrastructure and workload access retain Entra identities. API caller authentication is deferred by D15. See D10-D11. |
| D7 | UPDATED: integrated delivery sequence | Full `make deploy` deploys the app and verifies smoke checks before deploying the health model and read-availability test. Keep component-only model deployment and separate live health-state exercises. |
| D8 | RESOLVED: Make interface | Prefer `make deploy` and `make deploy-<component>`, with `PARAMS=infra/parameters/local.bicepparam`. Also support the originally requested `make deploy sql` shorthand with explicit goal dispatch. |

### Additional decisions and remaining review

| ID | Review item | Recommendation / consequence |
| --- | --- | --- |
| D9 | ACCEPTED: development-IP access | Private workload access, with public AKS API/SQL/ACR endpoints restricted to the developer `/32` where needed for administration/bootstrap/push. Only the Developer option retains a public APIM origin; Premium v2 uses Private Link. Record conflicts with private-only controls rather than labeling exceptions compliant. No internal agent work is added. |
| D10 | ACCEPTED FOR NOW: private HTTP Gateway API ingress | Use AKS application-routing Gateway API (`approuting-istio`) with an internal load balancer, an HTTP port 80 listener, and an `HTTPRoute` to Inventory. APIM -> gateway -> application traffic is unencrypted; record the lab exception in the control review. Client -> AFD -> APIM remains HTTPS. Investigate HTTPS separately in the TODO / follow-up section. |
| D11 | SUPERSEDED FOR NOW by D15: personal tokens | Original design used interactive delegated Entra OAuth tokens validated by APIM. Caller authentication is now deferred; revisit the approach in the authentication follow-up. Never store tokens in parameters, source, outputs, or logs. |
| D12 | ACCEPTED: shared parameter contract | Use Bicep `extends` with one typed `config` object accepted by deployment wrappers. Share the same environment file for full and component deployments; wrappers map only relevant fields to focused resource modules. |
| D13 | ACCEPTED: README diagram | Include a simple complete architecture diagram showing the request path, private gateway, both APIs/databases, ACR, monitoring, health model, and deployment-only SRE Agent. Distinguish target architecture from resources already implemented. |
| D14 | ACCEPTED: SRE Agent deployment only | Add Azure SRE Agent as an independently deployable infrastructure component and part of full deployment. Provision required identities/diagnostics and operator access only; no custom agent logic, connectors, incident triggers, runbooks, or remediation permissions. |
| D15 | ACCEPTED FOR NOW: anonymous API callers | Remove API caller authentication and app-registration/token requirements for the initial lab. Public AFD allows anonymous stock reads and adjustments. Keep AFD-only NSG/FDID origin restrictions, WAF, shared per-API rate limiting, and all infrastructure/workload Entra controls. Use disposable data only and restore authentication before non-lab use or sensitive data. |
| D16 | ACCEPTED: remote image builds | Use `az acr build`; no Docker on the developer laptop. A VNet-connected managed ACR Tasks pool preserves the private registry and developer-only public allowlist. Local Trivy scans pushed digests before deployment. Pool preview availability/quota and pool/NAT costs require live verification. Internal CI remains out of scope. |

### Resolved networking topology and ingress

The [feature matrix](https://learn.microsoft.com/en-us/azure/api-management/api-management-features)
does show Developer support for all three relevant rows: inbound private
endpoints, VNet injection, and connection to VNet-isolated backends. Those rows
describe individual capabilities, not every supported combination.

The [private endpoint limitations](https://learn.microsoft.com/en-us/azure/api-management/private-endpoint#limitations)
explicitly state that classic-tier private endpoints are not supported on
instances injected into an internal or external VNet. The
[Front Door integration guide](https://learn.microsoft.com/en-us/azure/frontdoor/standard-premium/how-to-enable-private-link-apim)
also requires v1 APIM origins to be in public, not VNet, mode.

Thus the sources are consistent: Developer can use VNet injection to reach private
backends, OR use native inbound Private Link, but not both simultaneously.
Front Door Private Link requires **Front Door Premium**. An inbound private
endpoint provides neither outbound backend routing nor application encryption.

D1 now retains that Developer option while selecting Premium v2 for the fresh
local lab. Current documentation explicitly supports Front Door Premium Private
Link with Premium v2 VNet injection:

```text
Client --HTTPS--> AFD --HTTPS/Private Link--> APIM Premium v2
                         FDID policy                  |
                                              private VNet routing
                                                     |
                                       HTTP/internal Gateway API listener
                                                     |
                                           Inventory -> Catalog
```

In the optional Developer mode, the APIM gateway remains publicly addressed but restricted to AFD. Header matching
alone is spoofable, while the service tag alone permits other customers' Front
Door profiles; both controls are required. Restrict gateway port 443 from
`AzureFrontDoor.Backend`, deny other gateway sources (including unintended VNet
paths), and preserve APIM management, load-balancer probes, and required outbound
dependencies with separate scoped rules. Global policy inheritance must not allow
an API/operation policy to bypass the FDID check.

Premium v2 requires a fresh internally injected instance in a dedicated delegated
subnet and Front Door Premium. The launcher creates the profile before APIM,
creates the private origin after APIM, approves only its uniquely marked request,
then disables/verifies public network access before workload stages. Existing
disabled access is preserved on reruns. Developer keeps its required public
gateway. The new Premium v2 path is not yet live-validated.

For D10, the managed Gateway API implementation supports HTTP without a TLS
certificate. Explicit internal-load-balancer configuration is required: its
default example creates a public load balancer. Restrict private gateway access
to APIM, retain required probes, and route only Inventory; Catalog stays internal.
VNet peering provides reachability if APIM and AKS use separate VNets, not TLS.
Keep D10's plaintext/control exception visible in documentation and source review.
HTTPS is follow-up work, not a blocker for the initial application milestone.

## Proposed project structure

Keep the five requested infrastructure components and add explicit ownership for
shared networking and monitoring dependencies:

```text
infra/
  parameters/
    base.bicepparam       # Tracked placeholders/shared defaults, using none
    local.bicepparam      # Ignored local overrides, extends base
    .generated/          # Ignored template-bound leaf parameter files/output
  deployments/   # Full/component wrappers sharing the typed config contract
  network/       # VNet, subnets, NSGs, private DNS, explicit developer IP rules
  sql/           # SQL databases, identities, private endpoint, bootstrap
  aks/           # Cluster, identity, registry access, private connectivity
  afd/           # Front Door, WAF, HTTPS routes to restricted public APIM origin
  apim/          # APIM, API import, backend configuration, policies
  acr/           # Registry, private endpoint, access configuration
  monitoring/    # Workspaces, Application Insights, diagnostics
  sre-agent/     # Azure SRE Agent resource/identities only; no agent logic
  health-model/  # Deployed after app smoke checks: entities, signals, rollup
k8s/             # Namespace, service accounts, deployments, services, policies
scripts/         # Deployment orchestration, checks, image build, smoke/load tests
docs/            # Workshop steps, architecture, troubleshooting, public-safe evidence
services/        # Existing applications and shared code
Makefile
TASKS.md
```

Use Bicep consistently with the existing SQL module. Each component has a
documented parameter/output contract and can be deployed independently when its
dependencies already exist. Avoid duplicating ownership of shared resources.

## Shared Bicep parameter design

The recently introduced feature is
[extendable parameter files](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/bicep-extend):
`extends` inherits assignments and `base` accesses the inherited values. It
requires **Bicep CLI 0.44.1 or later**. Select and verify a compatible Azure CLI
version as part of toolchain preflight; do not assume its bundled Bicep is current.

```text
base.bicepparam                    using none; shared config/placeholders
  -> local.bicepparam              using none; local environment overrides
      -> .generated/main.bicepparam      using ../../deployments/main.bicep
      -> .generated/sql.bicepparam       using ../../deployments/sql.bicep
      -> .generated/aks.bicepparam       using ../../deployments/aks.bicep
      -> other component leaves
```

- The root and intermediate files use `using none`. A small generated leaf uses
  a literal `extends` path to the selected environment file and a literal `using`
  path to its deployment wrapper. No expression-based/dynamic `extends` is assumed.
- Generate only binding files, not copied configuration values. Full and component
  commands select the same `PARAMS` source; fresh-clone checks can use the tracked
  placeholder source without requiring someone's ignored lab file.
- All wrappers accept a common typed `config` parameter, using a shared exported
  type. Keep resource modules narrowly parameterized; wrappers perform the mapping.
  Subscription/tenant/resource-group selection is also consumed by the launcher,
  because a parameter value alone does not select an Azure CLI deployment scope.
- Inheritance does **not** filter unrelated parameters. A final parameter file
  must match its target template. One common `config` object avoids passing a
  union of top-level SQL/AKS/APIM parameters to incompatible templates.
- A file can extend only one parent; chains are supported. Only parameter
  assignments are inherited, not variables/types/functions. Overrides replace
  whole values; use explicit `...base.config` and nested spreads where needed.
- Keep discovered outputs (OIDC issuer, private addresses, principal IDs) separate
  from static environment inputs. Resolve current dependency outputs for each
  component; do not bake them into tracked or copied environment files.
- Use explicit incremental deployments and stable ownership. Component execution
  must not delete/recreate unrelated resources or implicitly deploy the entire
  environment. Full orchestration handles the non-Bicep image/SQL/Kubernetes steps.
- Compile every template-bound leaf, test inherited/overridden values and nested
  merges, and reject remaining placeholders before any Azure operation. Component
  checks should require only fields relevant to that component and its dependencies.
- Ignore `local.bicepparam` and generated files; never store access tokens,
  secrets, or certificates even in the ignored parameter file.

The shared/environment files remain unbound configuration layers. Implemented
typed wrappers and generated leaves bind them to deployment templates. Placeholder
values are rejected by deployment preflight; the tracked example is not a live
environment.

## Ordered implementation tasks

### 0. Approve architecture and establish the baseline

- [x] Apply accepted D1-D14. Record architecture,
  SKU/cost tradeoffs, access exceptions, and deployment prerequisites.
- [x] Create a reviewed baseline commit of the existing project, excluding local
  caches, databases, credentials, generated configuration, and temporary files.
  Review `services/test_smoke_tmp.py` before deciding whether to retain it.
- [x] Create each new feature on a separate branch based on the approved baseline;
  do not implement directly on `main`.
- [x] Reconcile README and `AGENTS.md` with the approved SQL-backed, branching
  dependency graph and new-environment scope.
- [x] Run the existing Catalog and Inventory tests before application changes.

**Exit:** Approved architecture and scope, reproducible baseline, no accidental
inclusion of local/generated or sensitive content.

### 1. Deployment contracts and compliance baseline

- [x] Define shared non-secret configuration, naming, tags, SKU choices, explicit
  target subscription/tenant, resource ownership, and stable deployment names.
- [x] Implement the shared parameter design: typed config, full/component wrappers,
  environment inheritance, generated bindings, version checks, and placeholder
  validation. Verify lab/generated configuration remains ignored by Git.
- [x] Define prerequisites: Azure CLI/Bicep, Make, image build tooling, kubectl,
  Python for tests, SQL tooling, permissions, provider registrations, and quotas.
- [ ] Read the complete applicable SFI/S360 control documentation through authorized
  Agency/EngHub tools, not just a general security checklist. Record source/version,
  applicability or justified non-applicability, and Bicep enforcement for each item:
  identity, networking, encryption, RBAC, image/dependency security, audit logs,
  resource ownership, and remediation/exception handling.
- [ ] Review Bicep source against those controls and record controls that require
  non-Bicep action or cannot be established by source review. Do not add live
  compliance checking or claim source review proves deployed compliance.
- [x] Keep internal control text, mappings, and exceptions in an authorized
  internal location; publish only public-safe implementation guidance/status.
- [x] Define module inputs/outputs, preflight failures, rerun behavior, readiness
  checks, timeouts, and safe handling of generated state.

**Exit:** Implementable deployment contracts and a source-review control matrix.
Unavailable control documentation limits the review explicitly; no live compliance
scanner or S360 service integration is required.

### 2. Shared networking and development-system access

- [x] Implement the VNet/subnets, NSGs, private DNS zones/links, and network paths
  required by the approved APIM/AKS/SQL/ACR topology.
- [x] Add the APIM-subnet NSG with `AzureFrontDoor.Backend` gateway access on
  TCP 443 and explicit denial of other gateway sources. Preserve documented
  APIM management/probe/dependency rules; do not hardcode AFD IP ranges.
- [x] Parameterize the development system's public IPv4 `/32`. Require explicit
  configuration/confirmation rather than automatically broadening access.
- [x] Implement approved AKS API authorized IP ranges and selected-network SQL/ACR
  access for that IP. Public endpoint access must be enabled for these exceptions;
  an allowlist cannot make a disabled public endpoint or private AKS API reachable.
- [x] Retain private SQL/ACR endpoints for workloads. Account for public versus
  private DNS resolution from the developer host and from AKS.
- [x] Document IP changes, NAT/VPN egress, rule removal, and relevant control gaps.
  Internal build agents, VPN/bastion provisioning, and CI deployment are out of scope.
- [x] Define outbound access for image/package retrieval, Entra authentication,
  Azure control-plane dependencies, and telemetry without broad inbound access.
- [x] Implement D10's private HTTP transport and internal address/DNS without
  introducing custom domains or user-managed certificates.
- [ ] Verify DNS and connectivity from the deployment environment and relevant
  application subnets; validate that unintended public paths are closed.

**Exit:** Workload connectivity and narrow developer access work; off-allowlist
access is rejected. Public-endpoint exceptions are explicit and source-reviewed.

### 3. Container registry and Kubernetes infrastructure

- [x] Implement `infra/acr` with the SKU required by approved private networking,
  admin credentials disabled, identity-based push/pull, developer IP restriction,
  and appropriate logging.
- [x] Provision a managed ACR Tasks pool (preview) on a dedicated subnet with
  outbound NAT, private registry DNS/access, and scoped developer Tasks permissions.
  Keep it at zero except while building; do not broaden registry firewall rules.
- [x] Replace local Docker builds with `az acr build` from committed service
  sources. Scan new/reused registry digests with local Trivy, and save deployment
  references only after both images pass. Remove temporary registry credentials.
- [ ] Verify remote build/push, daemon-free scans, build-pool scale-down after
  success/failure, region/quota support, and ongoing NAT/public-IP costs.
- [x] Implement `infra/aks` with approved API-server access, Entra/RBAC controls,
  local credentials disabled where supported, OIDC, and workload identity.
- [x] Configure node sizing, supported versions, upgrades, network policy, egress,
  monitoring hooks, and registry pull permissions appropriate to the lab.
- [x] Remotely build and publish both `linux/amd64` images from the existing `services/`
  build context; use immutable image references and retain build provenance.
- [x] Scan images/dependencies, remediate findings required by the agreed policy,
  and verify approved images can be pulled from AKS.

**Exit:** Independently deployable ACR/AKS modules and two usable, identifiable
application images with validated access controls.

### 4. SQL hardening and database bootstrap

- [x] Preserve the two databases and separate Entra workload identities.
- [x] Remove the default "allow Azure services" firewall rule; use private
  endpoint/DNS connectivity for AKS and only the explicit developer IP rule for
  public bootstrap/administration. No broad public SQL access.
- [x] Make Entra admin configuration explicit for human or automation deployment;
  avoid assuming that every deployer is a user.
- [x] Run database principal/schema initialization from the allowlisted development
  system using interactive Entra credentials, repeatable grants, and correct
  workload identity mapping.
- [x] Separate privileged schema/seed initialization from runtime access where
  required by the control baseline; remove routine `db_ddladmin` access and make
  only the application changes needed to support that separation.
- [x] Address repeated/concurrent initialization and preserve local SQLite
  development behavior.
- [ ] Verify each workload identity can access only its own database and has no
  unnecessary schema-management permissions.

**Exit:** Both services authenticate without SQL passwords over private workload
paths; developer bootstrap is restricted and repeatable, with least-privilege
runtime permissions and documented lab exceptions.

### 5. Kubernetes application manifests

- [x] Add the `inventory` namespace, separate service accounts, workload identity
  annotations/pod labels, ConfigMaps, Deployments, and ClusterIP Services.
- [x] Configure SQL server/database values, `CATALOG_URL`, telemetry settings, and
  immutable image references from module outputs without committing live secrets.
- [x] Add startup/liveness/readiness probes using the existing endpoint semantics;
  choose timeouts compatible with actual SQL connection behavior.
- [x] Set resource requests/limits, non-root execution, no privilege escalation,
  dropped capabilities, seccomp, and read-only filesystems with explicit writable
  mounts where the application/exporter needs them.
- [x] Add network policies allowing only required ingress/egress, including DNS,
  identity, SQL, telemetry, and Inventory-to-Catalog traffic.
- [x] Expose only Inventory to APIM through the approved private endpoint/ingress;
  keep Catalog internal unless a separately approved workshop need requires it.
- [x] Configure managed Gateway API CRDs and application routing
  Gateway API, then add an internal `Gateway` using `approuting-istio`, HTTP
  port 80, and an `HTTPRoute` to Inventory. Do not use the retired NGINX path.
- [ ] Verify the gateway has no public frontend, APIM can reach its private
  address, and other sources are blocked except required probes. No TLS Secret
  or certificate configuration is needed for the HTTP listener.
- [ ] Verify rollouts, pod restarts, identity token injection, and application
  reads/adjustments on the actual cluster.

**Exit:** Separate healthy workloads run with required connectivity and preserve
partial-failure behavior.

### 6. API Management and Front Door

- [x] Implement APIM Developer in external VNet mode with its identity and
  connectivity to the AKS private gateway.
- [x] Add parameter-selected Premium v2 internal injection, delegated subnet,
  private Front Door origin, guarded approval, and public-access lockdown.
- [ ] Validate a fresh Premium v2 lab end to end, including public-origin denial,
  Private Link approval, rerun safety, and telemetry.
- [x] Define Inventory's versioned OpenAPI import and configure the private
  backend, transport per D10, timeouts, and request correlation. Do not assume
  the current FastAPI service validates backend tokens.
- [x] Defer API caller authentication per D15; remove app-registration parameters,
  APIM JWT validation, and deployment/traffic bearer-token requirements.
  Track restoration in the authentication TODO below.
- [x] Strip any caller Authorization/subscription-key headers before forwarding,
  which does not consume it and is reached over private HTTP.
- [x] Use Azure-provided Front Door/APIM hostnames and platform-managed HTTPS;
  no custom domains, client certificates, or custom certificate provisioning.
- [x] Add a shared anonymous per-API rate limit and diagnostic settings;
  protect or omit development docs and management-only routes.
- [x] Implement Front Door HTTPS routing and WAF with an APIM public origin,
  correct host headers, and certificate validation for Developer mode; Premium v2
  uses the private HTTPS origin.
- [x] Add a global APIM policy rejecting missing/mismatched `X-Azure-FDID`.
  Obtain the expected profile ID from the AFD resource output, not the request.
  Ensure all API/operation policies inherit it and pair it with the NSG restriction.
- [x] Choose compatible Front Door/APIM probe methods and routes, exempting only
  the exact health probe from rate limiting without hiding failures with caching.
  Anonymous business access is the explicit D15 exception, not a probe bypass.
- [x] Disable API caching by default for reliable inventory behavior and signals.
- [x] Verify anonymous end-to-end lab stock reads and compensated adjustments.
- [ ] Verify shared rate limiting, rejected direct origin/backend access, and
  repeatable redeployment.
- [ ] Test direct APIM calls with a forged matching FDID are blocked by the NSG,
  and requests through a different AFD profile are rejected by the policy.

**Exit:** The approved secure Front Door -> APIM -> AKS request path works and
cannot be bypassed through an unintended public endpoint.

### 7A. Basic monitoring and running-app milestone

- [x] Implement provisioning for Application Insights and the required workspace(s). Distinguish
  Log Analytics from an Azure Monitor workspace for Prometheus; enable only the
  collection required by chosen signals and approved cost constraints.
- [x] Configure resource diagnostics, AKS collection, retention, telemetry access,
  sampling, and any required private monitoring connectivity.
- [ ] Verify request/dependency correlation across APIM, Inventory, Catalog, and
  SQL, with distinct service identities and no credentials/request bodies leaked.

**Milestone A exit:** Full deployment and component commands work; anonymous lab
requests traverse the full application path; tests, source-level control review,
basic telemetry, the deployment-only SRE Agent component, and recovery/cleanup
instructions are in place. The health model is not a prerequisite for accepting
the running app.

### 7B. Azure SRE Agent infrastructure only

- [ ] Confirm supported regions, model-provider availability/data handling, service
  registration, current ARM/Bicep API support, required properties, and cost.
  Record missing deployment automation support rather than inventing properties.
- [x] Add `infra/sre-agent` and its shared-config deployment wrapper. Parameterize
  the agent name, region, model provider, and operator principal; retain placeholders
  until values are supplied. Keep its region configurable independently of AKS.
- [ ] Deploy the agent resource and required system/user-assigned identities.
  Optional agent logging is omitted from the source: its documented
  connection-string integration does not establish Entra-only ingestion support.
  Do not weaken shared monitoring authentication to enable it.
- [x] Define only required platform permissions and scoped operator access (such
  as SRE Agent Administrator on the agent). Do not grant workload Contributor,
  subscription-wide access, or Kubernetes administration privileges.
- [ ] Validate the service's supported networking/access model against the lab
  controls. Its management/UI endpoint is not the AKS private gateway; do not
  assume the service can be placed behind that gateway or has private access.
- [x] Do not add custom instructions/subagents, repository or telemetry connectors,
  knowledge uploads, incident integrations, scheduled triggers, runbooks, or
  autonomous remediation. Do not run chats/investigations as a deployment test.
- [ ] Verify provisioning status, identities, intended role assignments, outputs,
  and idempotent redeployment. Provide resource ID/access URL without enabling
  operational workflows.
- [x] Document baseline/always-on costs even without custom logic, and include the
  agent plus owned identities/role assignments in guarded cleanup.

**Exit:** Azure SRE Agent is provisioned and accessible to the intended operator,
without configured workload integrations or custom agent behavior. Provisioning
does not claim the agent can diagnose or remediate the workshop.

### 7C. Health model deployment and live validation

- [ ] Confirm health-model availability, permissions, supported deployment APIs,
  and chosen signal costs only when beginning this follow-on phase.
- [x] Define workload and operation entities, infrastructure entities, and both
  databases. Model stock reads and stock adjustments separately so Catalog
  failure does not incorrectly imply total inventory unavailability.
- [x] Select signals for availability, errors, latency, pod readiness, and database
  dependencies; specify thresholds, evaluation windows, missing-data behavior,
  recovery criteria, and expected propagation delay.
- [x] Implement the health model using supported IaC/CLI interfaces; document any
  unavoidable manual steps rather than claiming unsupported automation.
- [x] Add shared signal-threshold/window/sample settings, provider/region/API
  preflight, and a read-only `make health-check` that rejects missing/stale evidence.
- [x] Add a Standard availability test through Front Door with
  read-operation-only error and missing-result signals; explicitly disable an
  existing test when configured off.
- [x] Add bounded duration/interval options to `make traffic` and best-effort
  model annotations for deployment, application rollout, faults and reset.
- [ ] Live-validate all KQL selectors and model-identity access, synthetic result
  ingestion with Entra-only Application Insights, baseline, Catalog partial
  failure, shared-dependency failure, missing data, and recovery.
- [ ] Add per-operation health objectives after agreeing the lab's availability
  targets; do not rely on root-only objectives to represent adjustment downtime.
- [ ] If approved, add a continuous adjustment-test runner with a dedicated test
  SKU, safe compensation, freshness evidence, bounded retries and cleanup.
- [ ] Add narrowly scoped health-state alerts/action groups if approved, with
  notifications disabled or routed safely during workshop failure exercises.

**Milestone B exit:** Real telemetry drives the model, and observed health rollup
matches operation-level dependency behavior. This phase follows, not blocks,
Milestone A.

### 8. Makefile orchestration

- [x] Implement `make help`, `make check`, and `make deploy` with prerequisite
  validation and explicit configuration.
- [x] Use `make deploy` and `make deploy-<component>` as canonical commands with
  `PARAMS=infra/parameters/local.bicepparam`; support `make deploy sql` and
  equivalent component shorthands for the originally requested interface.
- [x] Include `make deploy-sre-agent` / `make deploy sre-agent` using the same
  `PARAMS` source; include resource-only SRE Agent provisioning in full deployment.
- [x] Handle Make's multi-goal semantics explicitly: `make deploy sql` must select
  SQL only, not execute the full `deploy` target followed by an unrelated goal.
  Reject unknown/ambiguous selections and prevent unsafe parallel execution.
- [x] Pass module outputs to dependents without hardcoded resource IDs or secrets.
  Components must accept existing dependency inputs and report missing ones clearly.
- [x] Compile the selected parameter inheritance chain and use its resolved
  deployment context for explicit CLI scope selection. Test alternate parameter
  paths, nested overrides, missing dependencies, and rejection of placeholders.
- [x] Sequence deployments, image publication, schema bootstrap, manifests,
  API import, AFD profile-ID policy wiring, NSG restrictions, and SRE Agent
  provisioning correctly. Include the health model after successful application
  smoke checks in `make deploy`, retain its component-only target, and include it
  in full preflight and composed what-if.
- [x] Add bounded waits/retries for Azure provisioning, RBAC propagation, image
  availability, pod rollout, and telemetry ingestion; preserve actionable errors.
- [x] Add validation/what-if, smoke-test, traffic/fault-reset, and guarded cleanup
  targets with documented scope.
- [ ] Test fresh deployment, component-only updates, reruns, and resumption after
  partial failure. A rerun must not reset data or rotate identities unexpectedly.

**Exit:** One end-to-end command and independent component commands are
predictable, repeatable, and safe.

### 9. Validation and source-level control review

- [x] Run existing service tests plus focused tests for changed initialization,
  authentication, telemetry, and failure behavior.
- [ ] Build/lint Bicep, validate manifests/policies, check shell scripts, build both
  images, and test Make goal dispatch without provisioning unrelated resources.
- [x] Keep checks runnable locally. Internal CI/build-agent provisioning and Azure
  deployment pipeline work are out of scope for this phase.
- [ ] Verify live happy paths and negative cases: unauthorized API calls, direct
  backend bypass, cross-database access, missing dependencies, and failed rollout.
- [ ] Review every applicable documented control against Bicep and related
  manifests; remediate source-level gaps and record D9/D10 tradeoffs. No real-time
  S360 queries or live compliance assessment integration.
- [ ] Functionally verify developer IP restrictions and blocked unintended backend
  access, no stored cloud credentials, and required diagnostic collection. These
  deployment smoke tests are not an organizational compliance certification.

**Exit:** Functional checks and source-level control review are recorded;
unreviewable controls, unresolved findings, and lab exceptions are explicit.

### 10. Workshop guide, exercises, and cleanup

- [x] Keep the README's simple Mermaid architecture diagram current with the
  implemented topology. Include protocol/security boundaries, both SQL databases,
  image distribution, monitoring, health model, and the separate
  deployment-only SRE Agent. Do not imply SRE integrations already exist.
- [x] Document prerequisites, architecture, expected costs/deployment times,
  permissions, configuration, full deployment, and each component command.
- [x] Provide a bounded, anonymous lab traffic generator for stock reads and
  adjustments, with deterministic data preparation and no accidental overselling.
- [x] Add exercises for healthy baseline, Catalog errors/latency, Inventory
  errors/latency, and isolated database connectivity failure. API behavior and
  recovery belong to Milestone A; model-state exercises follow in Milestone B.
- [x] For every exercise document the expected API behavior, signal/state changes,
  observation window, recovery command, and return-to-healthy confirmation.
- [x] Keep fault injection opt-in and limited to this workshop environment;
  never exercise faults against the existing shared resources.
- [x] Explain that SQL/network failures can remove ready endpoints, while
  application fault injection deliberately leaves probes unaffected.
- [x] Add troubleshooting for private DNS, identity/RBAC, image pulls, SQL grants,
  APIM provisioning, NSG/FDID filtering, and missing/late telemetry.
- [x] Implement cleanup with explicit target confirmation and ownership checks;
  delete only workshop-owned resources in dependency-aware order and document
  SQL data loss, retained resources, and lingering billable resources.
- [ ] Complete a clean-environment walkthrough: deploy, rerun, component update,
  app-level exercises, recovery, cleanup, and confirmation of no unintended
  leftovers. Extend the walkthrough with model-state exercises after Milestone B.

**Exit:** A participant can complete the workshop and remove its resources using
the documented commands without undocumented manual fixes.

## Deployment dependency order

The Makefile can be developed incrementally alongside each module. The intended
resource execution order, once architectural decisions are approved, is:

```text
Parameter inheritance / source-control review / preflight / resource group
  -> Network + developer IP rules + core monitoring resources
  -> ACR + AKS
  -> SQL + federated identities (requires AKS OIDC issuer)
  -> Image publication + database bootstrap
  -> Kubernetes applications + private ingress
  -> APIM backend/API configuration
  -> Front Door + APIM global FDID policy + AFD-only gateway NSG rules
  -> Final diagnostics + functional checks + source-level control review
  -> Azure SRE Agent resource-only provisioning (no workload/logging connectors)
  -> Running app + app-level recovery/cleanup walkthrough (Milestone A)
  -> Health model + read-availability test (included in make deploy)
  -> Sustained traffic + model-state exercises (Milestone B)
```

Split resources from later wiring when necessary to avoid circular dependencies,
especially monitoring associations and Front Door profile-ID/APIM policy wiring.
Keep the APIM gateway fail-closed until the expected AFD profile ID is available;
never temporarily omit origin restrictions to work around ordering.
Independent component deployment means deploying that component against declared
existing prerequisites, not pretending it has no dependencies.

## Completion criteria

### Milestone A: running application

- [ ] The approved architecture is fully represented in infrastructure code and
  manifests, and both application tiers retain their separate images/pods.
- [ ] `make deploy` works from the documented execution environment; every
  requested component command updates only its intended scope.
- [ ] Anonymous lab traffic traverses Front Door and APIM to the APIs and SQL;
  direct origin/backend bypass paths are blocked. Caller authentication is D15's
  explicit temporary exception.
- [ ] Shared inherited configuration works for full and independent deployments;
  lab values/generated files are ignored and placeholders cannot be deployed.
- [ ] Basic correlated telemetry, app-level failures/recovery, relevant tests,
  and deployment checks work.
- [ ] Applicable SFI/S360 documentation has been reviewed against source; gaps and
  public-access/transport exceptions are recorded without claiming live compliance.
- [ ] No custom domains/certificates or internal build-agent work were introduced.
- [ ] README has a simple complete diagram that matches implementation, labels
  private HTTP clearly, and includes the health model.
- [ ] SRE Agent supports full and component deployment with only required
  infrastructure/identities; no custom logic, connectors, triggers, or remediation.
- [ ] Application workshop instructions, cost guidance, and safe cleanup have
  been exercised end to end.

### Milestone B: health-model workshop

- [ ] Verify integrated health-model deployment and demonstrate healthy,
  degraded, unhealthy, and recovered behavior appropriate to each operation.
- [ ] Complete model exercises, signal/rollup documentation, and model cleanup.

## TODO / follow-up: restore API caller authentication

Caller authentication is intentionally deferred by D15. Anyone reaching public
Front Door can read and adjust stock. NSG/FDID checks protect the origin, not
caller identity; WAF and rate limiting do not replace authentication.

- [ ] Choose and approve caller authentication before non-lab use or sensitive
  data: delegated Entra user tokens for personal identity, or evaluate an
  API-scoped subscription key if shared-secret access is sufficient.
- [ ] If using Entra, register the API audience/delegated scope, choose an approved
  interactive client, and document consent and token acquisition. Validate issuer,
  tenant, audience, expiry, scope, and permitted users without accepting ARM tokens.
- [ ] Restore required configuration and fail-closed APIM validation while
  preserving AFD NSG/FDID checks, header stripping, and the exact health probe.
- [ ] Update deployment preflight, smoke/traffic tooling, and rate limiting for
  the selected identity mechanism. Keep credentials out of parameters, source,
  deployment outputs, request URLs, and logs.
- [ ] Test missing/invalid/expired/wrong-audience/wrong-user credentials, allowed
  calls, token-free health probes, and blocked direct-origin/backend bypasses.
- [ ] Update README, workshop instructions, control exceptions, and acceptance
  checks; record live evidence before closing this follow-up.

## TODO / follow-up: HTTPS for private AKS ingress

This is intentionally deferred; D10 uses private HTTP for the initial lab.

- [ ] Determine which hops need encryption: APIM -> Gateway only, or also Gateway
  -> Inventory and Inventory -> Catalog. Gateway TLS termination alone leaves the
  in-cluster HTTP hops unencrypted.
- [ ] Review applicable encryption/issuer controls and choose an approved
  certificate source. Evaluate an organizational CA versus a lab-only private CA;
  do not assume a lab CA meets organizational requirements.
- [ ] Design private DNS and a server certificate with the matching DNS SAN,
  Key Vault storage/access, gateway certificate synchronization, and an HTTPS
  listener on port 443.
- [ ] Configure APIM's issuing-CA trust and HTTPS backend URL, preserving both
  certificate-chain and hostname validation.
- [ ] Automate certificate issuance/renewal, rotation, expiry monitoring, and
  cleanup; keep keys out of source, parameter files, and deployment logs. Do not
  recreate the CA or break APIM trust on ordinary redeployment.
- [ ] Test private DNS, trusted/untrusted and expired certificates, rotation,
  rollback, and blocked plaintext access after cutover.
- [ ] Review added infrastructure/cost, update the diagram/control matrix, and
  obtain approval before replacing the initial HTTP configuration.

## Public references used for planning

- [Azure Monitor health models overview](https://learn.microsoft.com/en-us/azure/azure-monitor/health-models/overview)
- [API Management feature matrix](https://learn.microsoft.com/en-us/azure/api-management/api-management-features)
- [API Management inbound private endpoints and classic-tier limitations](https://learn.microsoft.com/en-us/azure/api-management/private-endpoint)
- [Front Door Premium Private Link to API Management](https://learn.microsoft.com/en-us/azure/frontdoor/standard-premium/how-to-enable-private-link-apim)
- [Front Door origin security: service tag and FDID checks together](https://learn.microsoft.com/en-us/azure/frontdoor/origin-security)
- [AKS application-routing Gateway API: HTTP listeners and internal load balancers](https://learn.microsoft.com/en-us/azure/aks/app-routing-gateway-api)
- [Extendable Bicep parameter files: extends, base, and version requirements](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/bicep-extend)
- [Bicep parameter files: using none and template parameter matching](https://learn.microsoft.com/en-us/azure/azure-resource-manager/bicep/parameter-files)
- [Azure SRE Agent creation, identities, and optional integrations](https://learn.microsoft.com/en-us/azure/sre-agent/create-and-set-up)
- [Gateway API Azure DNS and Key Vault TLS integration](https://learn.microsoft.com/en-us/azure/aks/app-routing-gateway-api-dns-tls)
- [APIM custom CA trust](https://learn.microsoft.com/en-us/azure/api-management/api-management-howto-ca-certificates)

Recheck service/SKU/region support before deployment. No live Azure resources or
organizational compliance state were assessed as part of this implementation.
