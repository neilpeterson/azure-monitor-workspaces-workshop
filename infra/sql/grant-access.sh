#!/usr/bin/env bash
# Create a contained database user for each API's workload identity and grant it data + DDL access.
# Run as the SQL Entra admin after deploying main.bicep. Requires az login and go-sqlcmd (brew install sqlcmd),
# and a firewall rule for your IP (clientIpAddress parameter).
set -euo pipefail

RESOURCE_GROUP=${1:?usage: grant-access.sh <resource-group> [deployment-name]}
DEPLOYMENT=${2:-inventory-sql}

command -v sqlcmd >/dev/null || { echo "sqlcmd not found; install go-sqlcmd (brew install sqlcmd)" >&2; exit 1; }

outputs() { az deployment group show -g "$RESOURCE_GROUP" -n "$DEPLOYMENT" --query "properties.outputs.$1" -o tsv; }

SERVER=$(outputs "sqlServerFqdn.value")

outputs "services.value[].[database, identityName, clientId]" | while IFS=$'\t' read -r database identity client_id; do
  echo "Granting ${identity} access to database ${database}"
  # WITH SID avoids needing Microsoft Graph permissions on the SQL server to resolve the identity.
  sqlcmd -S "$SERVER" -d "$database" --authentication-method ActiveDirectoryDefault -b -Q "
    IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name = N'${identity}')
    BEGIN
        DECLARE @sid nvarchar(100) = CONVERT(nvarchar(100), CONVERT(varbinary(16), CAST('${client_id}' AS uniqueidentifier)), 1);
        EXEC(N'CREATE USER [${identity}] WITH SID = ' + @sid + N', TYPE = E');
    END;
    ALTER ROLE db_datareader ADD MEMBER [${identity}];
    ALTER ROLE db_datawriter ADD MEMBER [${identity}];
    ALTER ROLE db_ddladmin ADD MEMBER [${identity}];" </dev/null
done
