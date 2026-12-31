import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Path, Query, Request
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.catalog_client import CatalogClient, CatalogUnavailable
from app.models import (
    InsufficientStock,
    apply_adjustment,
    metadata,
    seed_sample_stock,
    stock_adjustments,
    stock_levels,
)
from app.schemas import SKU_PATTERN, Adjustment, AdjustmentRequest, StockLevel
from shared.db import Database, create_db_engine
from shared.web import add_common_routes, add_fault_injection

logger = logging.getLogger(__name__)

SkuPath = Path(pattern=SKU_PATTERN)


def create_app(engine: Engine | None = None, catalog: CatalogClient | None = None) -> FastAPI:
    database = Database(engine or create_db_engine(), metadata, seed=seed_sample_stock)
    catalog = catalog or CatalogClient()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            database.ensure_schema()
        except SQLAlchemyError:
            logger.exception("Database not reachable at startup; will retry on first request")
        yield

    app = FastAPI(title="Inventory API", version="1.0.0", lifespan=lifespan)
    app.state.database = database
    # Readiness checks only this service's database. Catalog is deliberately excluded so a Catalog
    # outage degrades stock adjustments without taking stock reads offline.
    add_common_routes(app, database)
    add_fault_injection(app)

    def db(request: Request) -> Database:
        request.app.state.database.ensure_schema()
        return request.app.state.database

    @app.get("/stock", response_model=list[StockLevel])
    def list_stock(
        request: Request,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        query = select(stock_levels).order_by(stock_levels.c.sku).limit(limit).offset(offset)
        with db(request).engine.connect() as conn:
            return [row._asdict() for row in conn.execute(query)]

    @app.get("/stock/{sku}", response_model=StockLevel)
    def get_stock(request: Request, sku: str = SkuPath):
        with db(request).engine.connect() as conn:
            row = conn.execute(select(stock_levels).where(stock_levels.c.sku == sku)).first()
        if row is None:
            raise HTTPException(status_code=404, detail="No stock record for SKU")
        return row._asdict()

    @app.get("/stock/{sku}/adjustments", response_model=list[Adjustment])
    def list_adjustments(request: Request, sku: str = SkuPath, limit: int = Query(default=50, ge=1, le=500)):
        query = (
            select(stock_adjustments)
            .where(stock_adjustments.c.sku == sku)
            .order_by(stock_adjustments.c.id.desc())
            .limit(limit)
        )
        with db(request).engine.connect() as conn:
            return [row._asdict() for row in conn.execute(query)]

    @app.post("/stock/{sku}/adjustments", response_model=Adjustment, status_code=201)
    def adjust_stock(request: Request, body: AdjustmentRequest, sku: str = SkuPath):
        if body.delta == 0:
            raise HTTPException(status_code=422, detail="delta must be non-zero")
        try:
            product = catalog.get_product(sku)
        except CatalogUnavailable as exc:
            logger.error("Catalog lookup failed for %s: %s", sku, exc)
            raise HTTPException(status_code=503, detail="Catalog API unavailable")
        if product is None:
            raise HTTPException(status_code=404, detail="Unknown SKU")
        if product.get("status") != "active" and body.delta > 0:
            raise HTTPException(status_code=409, detail="Cannot receive stock for a discontinued SKU")

        try:
            return apply_adjustment(db(request).engine, sku, body.delta, body.reason)
        except InsufficientStock as exc:
            raise HTTPException(status_code=409, detail=f"Insufficient stock: {exc.on_hand} on hand")

    return app
