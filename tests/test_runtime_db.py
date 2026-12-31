from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import os
import subprocess
import sys
from unittest.mock import Mock

import pytest
from sqlalchemy import Column, Integer, MetaData, Table, create_engine, event, insert, select
from sqlalchemy.exc import SQLAlchemyError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services"))
from shared.bootstrap import grants
from shared.db import Database


def test_runtime_mode_never_creates_or_seeds_and_recovers_after_bootstrap(tmp_path, monkeypatch):
    monkeypatch.setenv("DATABASE_INIT_MODE", "runtime")
    engine = create_engine(f"sqlite:///{tmp_path / 'runtime.db'}")
    metadata = MetaData()
    table = Table("sample", metadata, Column("id", Integer, primary_key=True))
    seed = Mock()
    db = Database(engine, metadata, seed)
    statements = []
    event.listen(engine, "before_cursor_execute", lambda conn, cursor, sql, *a: statements.append(sql))
    with pytest.raises(SQLAlchemyError):
        db.check()
    assert not any("CREATE" in s.upper() for s in statements)
    seed.assert_not_called()
    metadata.create_all(engine)
    with engine.begin() as conn:
        conn.execute(insert(table).values(id=1))
    statements.clear()
    db.check()
    db.check()
    assert not any("CREATE" in s.upper() or "INSERT" in s.upper() for s in statements)
    seed.assert_not_called()


def test_local_initialization_remains_idempotent_under_concurrency(tmp_path, monkeypatch):
    monkeypatch.delenv("DATABASE_INIT_MODE", raising=False)
    engine = create_engine(f"sqlite:///{tmp_path / 'local.db'}")
    metadata = MetaData()
    table = Table("sample", metadata, Column("id", Integer, primary_key=True))
    def seed(engine):
        with engine.begin() as conn:
            conn.execute(insert(table).values(id=1))
    db = Database(engine, metadata, seed)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda _: db.check(), range(8)))
    with engine.connect() as conn:
        assert list(conn.execute(select(table))) == [(1,)]


def test_runtime_principal_uses_client_sid_and_minimal_table_permissions():
    sql = grants("inventory", "00112233-4455-6677-8899-aabbccddeeff")
    assert "SID=0x33221100554477668899aabbccddeeff" in sql
    assert "GRANT SELECT, INSERT, UPDATE ON OBJECT::dbo.[stock_levels]" in sql
    assert "GRANT SELECT, INSERT ON OBJECT::dbo.[stock_adjustments]" in sql
    assert "DROP MEMBER" in sql and "ADD MEMBER" not in sql
    assert "DENY CREATE TABLE, ALTER ANY SCHEMA" in sql
    assert "DECLARE @rename nvarchar(max)=" in sql
    assert "EXEC sys.sp_executesql @rename" in sql
    assert "EXEC(N'ALTER USER '+QUOTENAME" not in sql
    assert "GRANT DELETE" not in sql
    with pytest.raises(ValueError):
        grants("inventory", "not-a-uuid")
    with pytest.raises(ValueError):
        grants("malicious';", "00112233-4455-6677-8899-aabbccddeeff")


@pytest.mark.parametrize("service,table,count", [
    ("catalog", "products", 5), ("inventory", "stock_levels", 5)])
def test_privileged_bootstrap_is_repeatable_and_runtime_can_read(service, table, count, tmp_path):
    root = Path(__file__).resolve().parents[1]
    url = f"sqlite:///{tmp_path / 'bootstrap.db'}"
    env = {**os.environ, "DATABASE_URL": url,
           "PYTHONPATH": os.pathsep.join([str(root / "services"), str(root / "services" / service)])}
    for key in ("APPLICATIONINSIGHTS_CONNECTION_STRING", "AZURE_FEDERATED_TOKEN_FILE"):
        env.pop(key, None)
    for _ in range(2):
        subprocess.run([sys.executable, "-m", "shared.bootstrap", "--service", service],
                       env=env, check=True, capture_output=True, timeout=30)
    env["DATABASE_INIT_MODE"] = "runtime"
    subprocess.run([sys.executable, "-c",
                    "from app.api import create_app; "
                    "from fastapi.testclient import TestClient; "
                    "client=TestClient(create_app()); "
                    "assert client.get('/readyz').status_code == 200"], env=env,
                   check=True, capture_output=True, timeout=30)
    from sqlalchemy import text
    with create_engine(url).connect() as conn:
        assert conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar_one() == count
