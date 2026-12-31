import logging
import os
import struct
import threading
from collections.abc import Callable
from urllib.parse import quote_plus

from sqlalchemy import MetaData, create_engine, event, select, text
from sqlalchemy.engine import Engine

from shared.telemetry import telemetry_enabled

logger = logging.getLogger(__name__)

# pyodbc connection attribute that accepts a Microsoft Entra access token.
_SQL_COPT_SS_ACCESS_TOKEN = 1256
_SQL_TOKEN_SCOPE = "https://database.windows.net/.default"


def create_db_engine(*, credential=None) -> Engine:
    """Create an engine from DATABASE_URL (local dev/tests) or SQL_SERVER + SQL_DATABASE (Azure SQL)."""
    url = os.getenv("DATABASE_URL")
    if url:
        connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
        engine = create_engine(url, connect_args=connect_args, pool_pre_ping=True)
    else:
        engine = _create_azure_sql_engine(os.environ["SQL_SERVER"], os.environ["SQL_DATABASE"], credential)

    if telemetry_enabled():
        from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor

        SQLAlchemyInstrumentor().instrument(engine=engine)
    return engine


def _create_azure_sql_engine(server: str, database: str, credential=None) -> Engine:
    from azure.identity import DefaultAzureCredential, WorkloadIdentityCredential

    # In AKS the workload identity webhook injects AZURE_FEDERATED_TOKEN_FILE; elsewhere fall back to az login etc.
    if credential is None:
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

    @event.listens_for(engine, "connect")
    def _limit_query_time(connection, connection_record):
        connection.timeout = 10

    return engine


class Database:
    """Local SQLite initializes lazily; deployed services only validate existing tables."""

    def __init__(self, engine: Engine, metadata: MetaData, seed: Callable[[Engine], None] | None = None):
        self.engine = engine
        self._metadata = metadata
        self._seed = seed
        self._mode = os.getenv("DATABASE_INIT_MODE", "local" if engine.dialect.name == "sqlite" else "runtime")
        if self._mode not in {"local", "runtime"}:
            raise ValueError("DATABASE_INIT_MODE must be local or runtime")
        if self._mode == "local" and engine.dialect.name != "sqlite":
            raise ValueError("local initialization is only supported for SQLite; run the privileged bootstrap")
        self._schema_ready = False
        self._lock = threading.Lock()

    def ensure_schema(self) -> None:
        if self._schema_ready:
            return
        with self._lock:
            if self._schema_ready:
                return
            if self._mode == "local":
                self._metadata.create_all(self.engine)
                if self._seed and os.getenv("SEED_SAMPLE_DATA", "true").lower() == "true":
                    self._seed(self.engine)
            else:
                with self.engine.connect() as conn:
                    for table in self._metadata.sorted_tables:
                        conn.execute(select(table).limit(0))
            self._schema_ready = True
            logger.info("Database schema is ready")

    def check(self) -> None:
        self.ensure_schema()
        with self.engine.connect() as conn:
            conn.execute(text("SELECT 1"))
