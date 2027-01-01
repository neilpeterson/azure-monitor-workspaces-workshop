# Troubleshooting

| Symptom | Check |
| --- | --- |
| Parameters rejected | Fill the reported field in ignored lab parameters; preserve nested properties using `...base.config.<section>`. Bicep must be 0.44.1+. |
| `.bicepparam` rejects dependency JSON | Use the updated launcher: it compiles inherited parameters and template to ARM JSON, then merges dependency values into one private parameter document. Do not mix a `.bicepparam` file with an extra JSON parameter file. |
| Firewall rejects a different client IP | Compare the service-reported IP with the configured developer `/32`. A proxy can use different or rotating egress for ACR, SQL, and AKS. Use approved stable egress; do not chase addresses by widening firewall ranges. |
| Public networking is no longer supported | The parameter file sets the removed `network.privateNetworkingEnabled: false`, or the resource group holds an old public lab. Deploy to a new resource group from a parameter file without that setting. Non-deployment commands such as `make smoke`, `fault`, `reset`, `traffic`, and `destroy` still accept the old file. |
| Component dependency missing | Deploy the named prerequisite or inspect its `workshop-<component>` deployment status; do not copy old resource IDs between environments. |
| AKS API inaccessible | Check the development host's real public NAT/VPN IPv4 against the configured `/32`, tenant/RBAC, and kubelogin. The public API allowlist does not expose application ingress. |
| Kubeconfig cluster does not match deployment state | Use the updated launcher. `az aks get-credentials --context` renames the cluster entry as well as the context; both must retain the actual deployed cluster name in the isolated kubeconfig. |
| ACR build fails | Check scoped ACR Tasks permissions, preview pool region/quota, private DNS, build subnet egress/NAT, and ACR run logs. Redeploy network and ACR for older labs. Do not open the registry firewall to bypass failures. |
| Build pool already active | Inspect current ACR runs. After interrupted work has finished, use `az acr agentpool update --registry <registry> --name build --count 0 --subscription <subscription>`. Do not stop another active build. |
| Image scan fails | Read `.lab/<environment-id>/<service>-scan.txt`: successful database download followed by exit 1 can mean HIGH/CRITICAL findings, not a download failure. Update the base/OS packages and dependencies in a new commit; do not bypass the gate. If scanning could not complete, check developer `/32`, registry access, and Trivy database connectivity. Docker is not required. |
| ImagePullBackOff | Check immutable reference, kubelet pull role propagation, private DNS, and ACR private endpoint. |
| SQL bootstrap fails | Sign in as the explicitly configured SQL Entra admin; verify workstation firewall rule and TLS/ODBC prerequisites. Azure resource Contributor is not a SQL database permission. |
| Runtime SQL authentication fails | Verify service account subject/namespace, pod workload identity label, client ID, tenant, OIDC issuer, and contained database user mapping. |
| Runtime tries DDL | Confirm runtime initialization is disabled and the privileged bootstrap completed. Do not restore `db_ddladmin` as a workaround. |
| Private gateway unavailable | Check managed Gateway API enablement, `Programmed` condition, internal load-balancer annotation, private IP, route references, NSGs, and probe permissions. |
| Gateway pods rejected by restricted Pod Security | The managed gateway needs `spec.template.spec.securityContext.seccompProfile.type: RuntimeDefault` in the `gateway-options` ConfigMap's `deployment` customization. Do not relax namespace enforcement or patch the reconciled Deployment directly. |
| APIM rejects AFD | Verify the profile GUID, not its resource ID, is compared to `X-Azure-FDID`; inspect policy inheritance. Developer requires the AFD backend service-tag NSG rule; Premium v2 requires an approved managed Private Link connection. |
| Premium v2 Private Link approval times out | Inspect this APIM instance's private endpoint connections and the Front Door origin. Only the uniquely marked lab request is auto-approved; do not approve unrelated requests or reopen public access. Check approval permissions, region availability, and connection status, then rerun `make deploy apim`. |
| APIM public-access verification times out | Azure can take more than 20 minutes to finish the network update. The launcher now allows approximately an hour per polling phase, plus API latency. A local timeout does not cancel Azure's update: wait until APIM leaves `Updating` before retrying, and verify `publicNetworkAccess` is `Disabled`. |
| APIM SKU/network mode mismatch | Set the same `config.apim.skuName` throughout. Premium v2 requires a fresh internally injected instance and delegated subnet; existing Developer resources cannot be converted in place. Redeploy the prerequisite network/AFD components with the selected mode only as part of the planned fresh environment. |
| APIM name reserved after deletion | APIM soft-delete retains its name for 48 hours. Purge only the deleted lab instance or wait. Premium v2 uses a different `-v2` name from Developer, but repeated same-mode rebuilds can still hit retention. |
| AFD origin unhealthy | Check APIM HTTPS host/SNI, the dedicated probe route, FDID enforcement, and provisioning completion. Only the exact health-probe operation bypasses rate limiting. |
| AFD returns 504 while AKS is healthy | Check APIM Resource Health as well as Front Door/APIM diagnostics. Developer-tier platform upgrades can make the gateway unavailable even when provisioning state is `Succeeded`. Wait for platform recovery before retrying; do not widen firewall rules to work around an upgrade outage. |
| API returns 401/403 | Caller authentication is deferred. Check AFD WAF, NSG/FDID restrictions, the requested hostname/route, and whether an older APIM policy is still deployed. Do not remove origin restrictions. |
| API returns 429 | Anonymous business requests share a per-API limit (default 60/minute), including all callers and smoke/traffic runs. Wait for renewal and lower traffic volume; probes have a separate exemption. |
| Missing telemetry | Check workspace/App Insights configuration, outbound HTTPS, role names, sampling, ingestion latency, and that requests actually hit the service. |
| SRE Agent cannot deploy | Verify resource provider, supported region/API, required service fields, identity/RBAC permissions and current service availability. Do not add workload privileges or connectors to make provisioning succeed. |

Investigate from the isolated lab and keep tokens, connection strings, exported
state, and internal control evidence out of public issues and source control.
