import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine

from app.api import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("SEED_SAMPLE_DATA", "false")
    engine = create_engine(f"sqlite:///{tmp_path / 'catalog.db'}", connect_args={"check_same_thread": False})
    with TestClient(create_app(engine)) as test_client:
        yield test_client


NEW_PRODUCT = {"sku": "SKU-9001", "name": "Test widget", "unit_price": "9.99"}


def test_create_and_get_product(client):
    created = client.post("/products", json=NEW_PRODUCT)
    assert created.status_code == 201
    assert created.json()["status"] == "active"

    fetched = client.get("/products/SKU-9001")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Test widget"


def test_duplicate_product_conflicts(client):
    client.post("/products", json=NEW_PRODUCT)
    assert client.post("/products", json=NEW_PRODUCT).status_code == 409


def test_unknown_product_is_404(client):
    assert client.get("/products/SKU-0000").status_code == 404
    assert client.patch("/products/SKU-0000", json={"status": "discontinued"}).status_code == 404


def test_discontinue_and_filter_by_status(client):
    client.post("/products", json=NEW_PRODUCT)
    client.post("/products", json={**NEW_PRODUCT, "sku": "SKU-9002"})

    updated = client.patch("/products/SKU-9001", json={"status": "discontinued"})
    assert updated.json()["status"] == "discontinued"

    active = client.get("/products", params={"status": "active"}).json()
    assert [p["sku"] for p in active] == ["SKU-9002"]


def test_readiness_reports_database(client):
    assert client.get("/readyz").status_code == 200


def test_database_outage_returns_503(tmp_path, monkeypatch):
    monkeypatch.setenv("SEED_SAMPLE_DATA", "false")
    # A path inside a missing directory makes every connection attempt fail.
    engine = create_engine(f"sqlite:///{tmp_path / 'missing' / 'catalog.db'}")
    with TestClient(create_app(engine)) as client:
        assert client.get("/healthz").status_code == 200
        assert client.get("/readyz").status_code == 503
        assert client.get("/products").status_code == 503


def test_seeds_sample_products(tmp_path, monkeypatch):
    monkeypatch.setenv("SEED_SAMPLE_DATA", "true")
    engine = create_engine(f"sqlite:///{tmp_path / 'catalog.db'}")
    with TestClient(create_app(engine)) as client:
        assert len(client.get("/products").json()) == 5


def test_fault_injection_spares_probes(tmp_path, monkeypatch):
    monkeypatch.setenv("FAULT_ERROR_RATE", "1")
    engine = create_engine(f"sqlite:///{tmp_path / 'catalog.db'}")
    with TestClient(create_app(engine)) as client:
        assert client.get("/products").status_code == 500
        assert client.get("/healthz").status_code == 200
