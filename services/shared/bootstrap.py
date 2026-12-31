"""Privileged, developer-side schema/seed setup; never run by workload pods."""

import argparse
import importlib
import os
import uuid

from sqlalchemy import text

from shared.db import create_db_engine


def grants(service: str, client_id: str) -> str:
    if service not in {"catalog", "inventory"}:
        raise ValueError("Unknown service")
    # SQL external application principals use the application/client ID as SID,
    # not the service principal object ID. Avoid a Microsoft Graph lookup.
    sid = "0x" + uuid.UUID(client_id).bytes_le.hex()
    user = f"{service}-runtime"
    statements = [
        f"DECLARE @old sysname=(SELECT name FROM sys.database_principals WHERE sid={sid}); "
        f"IF @old IS NOT NULL AND @old <> N'{user}' BEGIN "
        "IF @old IN (N'dbo', N'guest') THROW 50003, 'Refusing to rename database owner', 1; "
        f"DECLARE @rename nvarchar(max)=N'ALTER USER '+QUOTENAME(@old)+N' WITH NAME=[{user}]'; "
        "EXEC sys.sp_executesql @rename; END;",
        f"IF EXISTS (SELECT 1 FROM sys.database_principals WHERE name=N'{user}' AND sid <> {sid}) "
        f"THROW 50001, 'Existing runtime principal has a different SID', 1;",
        f"IF NOT EXISTS (SELECT 1 FROM sys.database_principals WHERE name=N'{user}') "
        f"CREATE USER [{user}] WITH SID={sid}, TYPE=E;",
    ]
    for role in ("db_owner", "db_ddladmin", "db_datareader", "db_datawriter"):
        statements.append(
            f"IF IS_ROLEMEMBER(N'{role}', N'{user}') = 1 ALTER ROLE [{role}] DROP MEMBER [{user}];"
        )
    tables = (
        {"products": "SELECT, INSERT, UPDATE"} if service == "catalog"
        else {"stock_levels": "SELECT, INSERT, UPDATE", "stock_adjustments": "SELECT, INSERT"}
    )
    statements.append(f"GRANT CONNECT TO [{user}];")
    for table, permissions in tables.items():
        statements.append(f"GRANT {permissions} ON OBJECT::dbo.[{table}] TO [{user}];")
    statements.append(f"DENY CREATE TABLE, ALTER ANY SCHEMA TO [{user}];")
    return "\n".join(statements)


def bootstrap(service: str, client_id: str | None = None) -> None:
    from azure.identity import AzureCliCredential

    models = importlib.import_module("app.models")
    seed = getattr(models, "seed_sample_products" if service == "catalog" else "seed_sample_stock")
    engine = create_db_engine(credential=AzureCliCredential(process_timeout=30))
    try:
        if engine.dialect.name == "sqlite":
            models.metadata.create_all(engine)
            seed(engine)
            return
        if not client_id:
            raise ValueError("Azure SQL bootstrap requires --client-id")
        sql = grants(service, client_id)
        # Session lock spans DDL and the seed's separate transaction; a transaction
        # lock would block the seed connection on the newly created tables.
        with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
            conn.exec_driver_sql(
                "DECLARE @result int; EXEC @result = sys.sp_getapplock "
                "@Resource=N'health-model-bootstrap', @LockMode='Exclusive', "
                "@LockOwner='Session', @LockTimeout=5000; "
                "IF @result < 0 THROW 50002, 'Bootstrap lock timed out', 1;"
            )
            try:
                models.metadata.create_all(conn)
                seed(engine)
                conn.execute(text(sql))
            finally:
                conn.exec_driver_sql(
                    "EXEC sys.sp_releaseapplock @Resource=N'health-model-bootstrap', @LockOwner='Session';"
                )
    finally:
        engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--service", required=True, choices=["catalog", "inventory"])
    parser.add_argument("--client-id")
    args = parser.parse_args()
    if os.getenv("AZURE_FEDERATED_TOKEN_FILE"):
        parser.error("Bootstrap must use privileged developer credentials, not a workload identity")
    bootstrap(args.service, args.client_id)


if __name__ == "__main__":
    main()
