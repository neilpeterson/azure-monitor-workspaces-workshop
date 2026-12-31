from datetime import datetime
from decimal import Decimal
from enum import Enum

from pydantic import BaseModel, Field

SKU_PATTERN = r"^[A-Z0-9][A-Z0-9-]{0,63}$"


class ProductStatus(str, Enum):
    active = "active"
    discontinued = "discontinued"


class ProductCreate(BaseModel):
    sku: str = Field(pattern=SKU_PATTERN)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=1000)
    unit_price: Decimal = Field(ge=0, max_digits=10, decimal_places=2)
    status: ProductStatus = ProductStatus.active


class ProductUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    unit_price: Decimal | None = Field(default=None, ge=0, max_digits=10, decimal_places=2)
    status: ProductStatus | None = None


class Product(ProductCreate):
    created_at: datetime
    updated_at: datetime
