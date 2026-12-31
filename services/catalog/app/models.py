from datetime import datetime, timezone
from decimal import Decimal

from sqlalchemy import Column, DateTime, MetaData, Numeric, String, Table, func, insert, select
from sqlalchemy.engine import Engine
from sqlalchemy.exc import IntegrityError

metadata = MetaData()

products = Table(
    "products",
    metadata,
    Column("sku", String(64), primary_key=True),
    Column("name", String(200), nullable=False),
    Column("description", String(1000), nullable=False),
    Column("unit_price", Numeric(10, 2), nullable=False),
    Column("status", String(20), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

_SAMPLE_PRODUCTS = [
    ("SKU-1001", "Widget", "Standard widget", "4.99"),
    ("SKU-1002", "Gadget", "Multi-purpose gadget", "12.50"),
    ("SKU-1003", "Sprocket", "Steel sprocket, 24 teeth", "7.25"),
    ("SKU-1004", "Flange", "Stainless flange", "3.10"),
    ("SKU-1005", "Gizmo", "Deluxe gizmo", "29.99"),
]


def seed_sample_products(engine: Engine) -> None:
    with engine.begin() as conn:
        if conn.execute(select(func.count()).select_from(products)).scalar_one() > 0:
            return
        now = datetime.now(timezone.utc)
        rows = [
            {
                "sku": sku,
                "name": name,
                "description": description,
                "unit_price": Decimal(price),
                "status": "active",
                "created_at": now,
                "updated_at": now,
            }
            for sku, name, description, price in _SAMPLE_PRODUCTS
        ]
        try:
            conn.execute(insert(products), rows)
        except IntegrityError:
            pass  # Another replica seeded concurrently.
