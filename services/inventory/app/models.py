from datetime import datetime, timezone

from sqlalchemy import (
    Column,
    DateTime,
    Integer,
    MetaData,
    String,
    Table,
    func,
    insert,
    select,
    update,
)
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import IntegrityError

metadata = MetaData()

stock_levels = Table(
    "stock_levels",
    metadata,
    Column("sku", String(64), primary_key=True),
    Column("on_hand", Integer, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)

stock_adjustments = Table(
    "stock_adjustments",
    metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("sku", String(64), nullable=False, index=True),
    Column("delta", Integer, nullable=False),
    Column("reason", String(200), nullable=False),
    Column("on_hand_after", Integer, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
)


class InsufficientStock(Exception):
    def __init__(self, on_hand: int):
        super().__init__(f"Insufficient stock: {on_hand} on hand")
        self.on_hand = on_hand


def apply_adjustment(engine: Engine, sku: str, delta: int, reason: str) -> dict:
    """Atomically change stock for a SKU and record the adjustment. Stock can never go negative."""
    # A second attempt is needed only if another request created the SKU's first stock row concurrently.
    for _ in range(2):
        try:
            with engine.begin() as conn:
                return _apply_adjustment(conn, sku, delta, reason)
        except IntegrityError:
            continue
    raise RuntimeError(f"Could not apply adjustment for {sku} after retry")


def _apply_adjustment(conn: Connection, sku: str, delta: int, reason: str) -> dict:
    now = datetime.now(timezone.utc)
    result = conn.execute(
        update(stock_levels)
        .where(stock_levels.c.sku == sku, stock_levels.c.on_hand + delta >= 0)
        .values(on_hand=stock_levels.c.on_hand + delta, updated_at=now)
    )
    if result.rowcount == 0:
        current = conn.execute(select(stock_levels.c.on_hand).where(stock_levels.c.sku == sku)).scalar_one_or_none()
        if current is not None or delta < 0:
            raise InsufficientStock(current or 0)
        conn.execute(insert(stock_levels).values(sku=sku, on_hand=delta, updated_at=now))

    on_hand = conn.execute(select(stock_levels.c.on_hand).where(stock_levels.c.sku == sku)).scalar_one()
    adjustment = {"sku": sku, "delta": delta, "reason": reason, "on_hand_after": on_hand, "created_at": now}
    adjustment["id"] = conn.execute(insert(stock_adjustments).values(**adjustment)).inserted_primary_key[0]
    return adjustment


_SAMPLE_STOCK = {"SKU-1001": 120, "SKU-1002": 45, "SKU-1003": 300, "SKU-1004": 0, "SKU-1005": 12}


def seed_sample_stock(engine: Engine) -> None:
    with engine.begin() as conn:
        if conn.execute(select(func.count()).select_from(stock_levels)).scalar_one() > 0:
            return
        now = datetime.now(timezone.utc)
        try:
            conn.execute(
                insert(stock_levels),
                [{"sku": sku, "on_hand": qty, "updated_at": now} for sku, qty in _SAMPLE_STOCK.items()],
            )
        except IntegrityError:
            pass  # Another replica seeded concurrently.
