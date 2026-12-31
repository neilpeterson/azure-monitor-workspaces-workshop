from datetime import datetime

from pydantic import BaseModel, Field

SKU_PATTERN = r"^[A-Z0-9][A-Z0-9-]{0,63}$"


class StockLevel(BaseModel):
    sku: str
    on_hand: int
    updated_at: datetime


class AdjustmentRequest(BaseModel):
    delta: int = Field(ge=-1_000_000, le=1_000_000, description="Units to add (positive) or remove (negative)")
    reason: str = Field(min_length=1, max_length=200)


class Adjustment(BaseModel):
    id: int
    sku: str
    delta: int
    reason: str
    on_hand_after: int
    created_at: datetime
