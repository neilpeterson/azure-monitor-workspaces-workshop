import logging
import os
import struct
import threading
from collections.abc import Callable
from urllib.parse import quote_plus

from sqlalchemy import MetaData, create_engine, event, text
from sqlalchemy.engine import Engine

from shared.telemetry import telemetry_enabled

logger = logging.getLogger(__name__)

# pyodbc connection attribute that accepts a Microsoft Entra access token.
_SQL_COPT_SS_ACCESS_TOKEN = 1256
_SQL_TOKEN_SCOPE = "https://database.windows.net/.default"


def create_db_engine() -> Engine:
    """Create an engine from DATABASE_URL (local dev/tests) or SQL_SERVER + SQL_DATABASE (Azure SQL)."""
    url = os.getenv("DATABASE_URL")
    if url:
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    else:
        engine = _create_azure_sql_engine(os.environ["SQL_SERVER"], os.environ["SQL_DATABASE"])

    if telemetry_enabled():
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        SQLAlchemyInstrumentor().instrument(engine=engine)
    return engine


def _create_azure_sql_engine(server: str, database: str) -> Engine:
    from azure.identity import DefaultAzureCredential, WorkloadIdentityCredential

    # In AKS the workload identity webhook injects AZURE_FEDERATED_TOKEN_FILE; elsewhere fall back to az login etc.
    credential = WorkloadIdentityCredential() if os.getenv("AZURE_FEDERATED_TOKEN_FILE") else DefaultAzureCredential()

    odbc = (
        "Driver={ODBC Driver 18 for SQL Server};"
        f"Server=tcp:{server},1433;Database={database};"
        "Encrypt=yes;TrustServerCertificate=no;Connection Timeout=15"
    )
    engine = create_engine(
        f"mssql+pyodbc:///?odbc_connect={quote_plus(odbc)}",
        pool_pre_ping=True,
        pool_recycle=1800,
        pool_size=5,
        max_overflow=5,
        pool_timeout=10,
    )

    @event.listens_for(engine, "do_connect")
    def _inject_access_token(dialect, conn_rec, cargs, cparams):
        token = credential.get_token(_SQL_TOKEN_SCOPE).token.encode("utf-16-le")
        cparams["attrs_before"] = {
            _SQL_COPT_SS_ACCESS_TOKEN: struct.pack(f"<I{len(token)}s", len(token), token)
        }

    return engine


class Database:
    """Owns the engine and lazily creates the service's schema, so pods can start while SQL is unreachable."""

    def __init__(self, engine: Engine, metadata: MetaData, seed: Callable[[Engine], None] | None = None):
        self.engine = engine
        self._metadata = metadata
        self._seed = seed
        self._schema_ready = False
        self._lock = threading.Lock()

    def ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self._lock:
            if self._schema_ready:
                return
            self._metadata.create_all(self.engine)
            if self._seed and os.getenv("SEED_SAMPLE_DATA", "true").lower() == "true":
                self._seed(self.engine)
            self._schema_ready = True
            logger.info("Database schema is ready")

    def check(self) -> None:
        self.ensure_schema()
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
