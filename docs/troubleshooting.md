# Troubleshooting

| Symptom | Check |
| --- | --- |
| Parameters rejected | Fill the reported field in ignored lab parameters; preserve nested properties using `...base.config.<section>`. Bicep must be 0.44.1+. |
| Component dependency missing | Deploy the named prerequisite or inspect its `workshop-<component>` deployment status; do not copy old resource IDs between environments. |
| AKS API inaccessible | Check the development host's real public NAT/VPN IPv4 against the configured `/32`, tenant/RBAC, and kubelogin. The public API allowlist does not expose application ingress. |
| ACR push fails | Check developer IP rule, Entra push role, local Docker login and daemon. Private ACR access from AKS does not grant workstation access. |
| ImagePullBackOff | Check immutable reference, kubelet pull role propagation, private DNS, and ACR private endpoint. |
| SQL bootstrap fails | Sign in as the explicitly configured SQL Entra admin; verify workstation firewall rule and TLS/ODBC prerequisites. Azure resource Contributor is not a SQL database permission. |
| Runtime SQL authentication fails | Verify service account subject/namespace, pod workload identity label, client ID, tenant, OIDC issuer, and contained database user mapping. |
| Runtime tries DDL | Confirm runtime initialization is disabled and the privileged bootstrap completed. Do not restore `db_ddladmin` as a workaround. |
| Private gateway unavailable | Check managed Gateway API enablement, `Programmed` condition, internal load-balancer annotation, private IP, route references, NSGs, and probe permissions. |
| APIM rejects AFD | Verify the profile GUID, not its resource ID, is compared to `X-Azure-FDID`; inspect policy inheritance and the AFD backend service-tag NSG rule. |
| AFD origin unhealthy | Check APIM HTTPS host/SNI, the dedicated probe route, FDID enforcement, and provisioning completion. Probe authentication exceptions must not apply to business operations. |
| API returns 401/403 | Use a delegated token for the configured audience/scope/tenant, not an ARM access token or PAT. |
| Missing telemetry | Check workspace/App Insights configuration, outbound HTTPS, role names, sampling, ingestion latency, and that requests actually hit the service. |
| SRE Agent cannot deploy | Verify resource provider, supported region/API, required service fields, identity/RBAC permissions and current service availability. Do not add workload privileges or connectors to make provisioning succeed. |

Investigate from the isolated lab and keep tokens, connection strings, exported
state, and internal control evidence out of public issues and source control.
