import asyncio
import logging
import os
import random

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError

from shared.db import Database

logger = logging.getLogger(__name__)

PROBE_PATHS = {"/healthz", "/readyz"}


def add_common_routes(app: FastAPI, database: Database) -> None:
    @app.get("/healthz", include_in_schema=False)
    def healthz():
        return {"status": "ok"}

    @app.get("/readyz", include_in_schema=False)
    def readyz():
        try:
            database.check()
        except SQLAlchemyError:
            logger.exception("Readiness check failed: database unavailable")
            return JSONResponse({"status": "unavailable", "dependency": "database"}, status_code=503)
        return {"status": "ready"}

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError):
        logger.error("Database error on %s %s: %s", request.method, request.url.path, exc)
        return JSONResponse({"detail": "Database unavailable"}, status_code=503)


def add_fault_injection(app: FastAPI) -> None:
    """Inject latency and/or errors from env vars so the health model can be exercised on demand."""
    latency_ms = int(os.getenv("FAULT_LATENCY_MS", "0"))
    error_rate = float(os.getenv("FAULT_ERROR_RATE", "0"))
    if not 0 <= error_rate <= 1:
        raise ValueError("FAULT_ERROR_RATE must be between 0 and 1")
    if latency_ms <= 0 and error_rate == 0:
        return

    logger.warning("Fault injection enabled: latency_ms=%s error_rate=%s", latency_ms, error_rate)

    @app.middleware("http")
    async def inject_faults(request: Request, call_next):
        if request.url.path not in PROBE_PATHS:
            if latency_ms > 0:
                await asyncio.sleep(latency_ms / 1000)
            if random.random() < error_rate:
                return JSONResponse({"detail": "Injected fault"}, status_code=500)
        return await call_next(request)
