# Source-level security review

This is a public-safe implementation checklist, not SFI/S360 certification.
Authoritative control applicability and complete organizational review remain an
owner approval gate. Do not copy internal control documents or findings here.
No live compliance service is queried by the deployment tooling.

## Intentional lab exceptions

The table's network controls describe private mode. Public mode
(`config.network.privateNetworkingEnabled: false`) deliberately replaces those
controls: APIM has only the spoofable FDID header guard, APIM-to-AKS HTTP uses
public endpoints restricted to APIM IPs, SQL admits the AKS outbound/developer
IPs, and ACR is public but authenticated. There are no private endpoints or
build pool. This mode is not equivalent origin isolation or transport security.
Its live negative-access checks are pending; see [the walkthrough](workshop.md#public-networking-option).

| Area | Design | Remaining approval or live evidence |
| --- | --- | --- |
| Application encryption | HTTPS to AFD and APIM; private HTTP from APIM through the gateway and between APIs | Accepted lab design, not proof of an encryption-control exception; HTTPS follow-up in TASKS |
| Developer access | Public AKS control plane and SQL/ACR access limited to one public IPv4 `/32` | Confirm organizational policy permits selected public access |
| Origin isolation | Developer: public origin with AFD service-tag NSG + FDID. Premium v2: internal injection, approved Front Door Private Link, disabled public network access + FDID | Premium v2 live validation pending; verify private route, public-origin denial, wrong FDID rejection, and no unrelated endpoint approvals |
| API caller authentication | Temporarily disabled by explicit lab decision; public AFD permits anonymous stock reads and writes, with a shared per-API rate limit | Disposable lab data only; restore caller authentication per TASKS before non-lab use or sensitive data. Origin restrictions are not user access control |
| Runtime identity | Entra workload identity per API, separate SQL databases, no passwords | Test cross-database denial and identity token renewal |
| Schema initialization | Explicit privileged bootstrap; runtime data access only | Confirm service principals have no DDL rights |
| Workload isolation | Non-root pods, resource limits, read-only root, seccomp, dropped capabilities, network policies | Inspect admission, actual routing, and outbound dependencies |
| Images | Remote `az acr build` on a private VNet-connected managed pool; developer-only public registry access retained; local Docker-free Trivy scan gates exact deployment digests | Build/push precedes scanning; failed images remain private but are not selected for deployment. Verify pool preview/permissions, private DNS, egress/NAT costs, scale-down, and final scan results |
| Telemetry | Scoped diagnostics and distinct service names; no request bodies or bearer tokens recorded intentionally | Inspect real emitted telemetry and retention |
| Agent access | SRE Agent infrastructure only, no workload connectors/remediation rights | Verify actual service defaults, permissions, availability and cost |
| Resource ownership | New resource group with matching workshop/environment tags | Confirm all deployment targets before running commands |

## Review procedure

1. Obtain the current, authoritative control set and applicability from the
   organization's service/security owner. Access only through approved internal
   tools and retain detailed evidence in an authorized internal location.
2. Map every applicable requirement to the Bicep/manifests, or document why source
   cannot establish it (tenant policy, deployed posture, operational process).
3. Resolve conflicts with the lab exceptions before deployment. Do not quietly
   weaken controls to make the workshop work.
4. Use `make check`, Bicep what-if, least-privilege review, and the staging test
   walkthrough as supporting evidence, not substitutes for the control review.
5. Record live verification separately from implementation. Unexecuted checks
   remain open.

## Evidence limitations

An initial documentation discovery pass found general and service-specific
guidance, not a complete authoritative control catalog for this lab's ownership.
Consequently, the complete SFI/S360 review remains **unverified**. No resource
posture, organizational compliance score, or live scan has been assessed.

Public references:

- [Front Door origin protection](https://learn.microsoft.com/azure/frontdoor/origin-security)
- [AKS workload identity](https://learn.microsoft.com/azure/aks/workload-identity-overview)
- [AKS security concepts](https://learn.microsoft.com/azure/aks/concepts-security)
- [Azure SQL Entra-only authentication](https://learn.microsoft.com/azure/azure-sql/database/authentication-azure-ad-only-authentication)
