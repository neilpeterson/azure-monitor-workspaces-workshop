import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, HTTPException, Path, Query, Request
from sqlalchemy import insert, select, update
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError, SQLAlchemyError

from app.models import metadata, products, seed_sample_products
from app.schemas import SKU_PATTERN, Product, ProductCreate, ProductStatus, ProductUpdate
from shared.db import Database, create_db_engine
from shared.web import add_common_routes, add_fault_injection

logger = logging.getLogger(__name__)

SkuPath = Path(pattern=SKU_PATTERN)


def create_app(engine: Engine | None = None) -> FastAPI:
    database = Database(engine or create_db_engine(), metadata, seed=seed_sample_products)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        try:
            database.ensure_schema()
        except SQLAlchemyError:
            logger.exception("Database not reachable at startup; will retry on first request")
        yield

    app = FastAPI(title="Catalog API", version="1.0.0", lifespan=lifespan)
    app.state.database = database
    add_common_routes(app, database)
    add_fault_injection(app)

    def db(request: Request) -> Database:
        request.app.state.database.ensure_schema()
        return request.app.state.database

    @app.get("/products", response_model=list[Product])
    def list_products(
        request: Request,
        status: ProductStatus | None = None,
        limit: int = Query(default=100, ge=1, le=500),
        offset: int = Query(default=0, ge=0),
    ):
        query = select(products).order_by(products.c.sku).limit(limit).offset(offset)
        if status:
            query = query.where(products.c.status == status.value)
        with db(request).engine.connect() as conn:
            return [row._asdict() for row in conn.execute(query)]

    @app.get("/products/{sku}", response_model=Product)
    def get_product(request: Request, sku: str = SkuPath):
        with db(request).engine.connect() as conn:
            row = conn.execute(select(products).where(products.c.sku == sku)).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return row._asdict()

    @app.post("/products", response_model=Product, status_code=201)
    def create_product(request: Request, body: ProductCreate):
        now = datetime.now(timezone.utc)
        values = {**body.model_dump(mode="python"), "status": body.status.value, "created_at": now, "updated_at": now}
        try:
            with db(request).engine.begin() as conn:
                conn.execute(insert(products).values(**values))
        except IntegrityError:
            raise HTTPException(status_code=409, detail="Product already exists")
        return values

    @app.patch("/products/{sku}", response_model=Product)
    def update_product(request: Request, body: ProductUpdate, sku: str = SkuPath):
        changes = body.model_dump(exclude_none=True)
        if "status" in changes:
            changes["status"] = changes["status"].value
        with db(request).engine.begin() as conn:
            if changes:
                changes["updated_at"] = datetime.now(timezone.utc)
                conn.execute(update(products).where(products.c.sku == sku).values(**changes))
            row = conn.execute(select(products).where(products.c.sku == sku)).first()
        if row is None:
            raise HTTPException(status_code=404, detail="Product not found")
        return row._asdict()

    return app
