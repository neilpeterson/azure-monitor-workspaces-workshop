import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.api import create_app
from app.catalog_client import CatalogUnavailable


class FakeCatalog:
    def __init__(self):
        self.products = {"SKU-1001": "active", "SKU-1002": "discontinued"}
        self.available = True

    def get_product(self, sku):
        if not self.available:
            raise CatalogUnavailable("connection refused")
        status = self.products.get(sku)
        return {"sku": sku, "status": status} if status else None


@pytest.fixture
def catalog():
    return FakeCatalog()


@pytest.fixture
def client(tmp_path, monkeypatch, catalog):
    monkeypatch.setenv("SEED_SAMPLE_DATA", "false")
    engine = create_engine(f"sqlite:///{tmp_path / 'inventory.db'}", connect_args={"check_same_thread": False})
    with TestClient(create_app(engine, catalog)) as test_client:
        yield test_client


def adjust(client, sku, delta):
    return client.post(f"/stock/{sku}/adjustments", json={"delta": delta, "reason": "test"})


def test_receive_then_remove_stock(client):
    assert adjust(client, "SKU-1001", 10).status_code == 201
    removed = adjust(client, "SKU-1001", -4)
    assert removed.status_code == 201
    assert removed.json()["on_hand_after"] == 6

    assert client.get("/stock/SKU-1001").json()["on_hand"] == 6
    history = client.get("/stock/SKU-1001/adjustments").json()
    assert [a["delta"] for a in history] == [-4, 10]


def test_stock_cannot_go_negative(client):
    adjust(client, "SKU-1001", 3)
    response = adjust(client, "SKU-1001", -5)
    assert response.status_code == 409
    assert client.get("/stock/SKU-1001").json()["on_hand"] == 3


def test_removing_unstocked_sku_conflicts(client):
    assert adjust(client, "SKU-1001", -1).status_code == 409
    assert client.get("/stock/SKU-1001").status_code == 404


def test_unknown_sku_is_rejected(client):
    assert adjust(client, "SKU-0000", 5).status_code == 404


def test_discontinued_sku_cannot_receive_stock(client):
    assert adjust(client, "SKU-1002", 5).status_code == 409


def test_zero_delta_is_rejected(client):
    assert adjust(client, "SKU-1001", 0).status_code == 422


def test_catalog_outage_blocks_adjustments_but_not_reads(client, catalog):
    adjust(client, "SKU-1001", 10)
    catalog.available = False

    assert adjust(client, "SKU-1001", 1).status_code == 503
    assert client.get("/stock/SKU-1001").json()["on_hand"] == 10
    assert client.get("/readyz").status_code == 200
