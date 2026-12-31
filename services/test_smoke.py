"""Offline two-tier request-path test with real Catalog and Inventory routers."""

import importlib
from pathlib import Path
import sys

from fastapi.testclient import TestClient
import requests

SERVICES = Path(__file__).resolve().parent


def load_api(service, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / service}.db")
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]
    monkeypatch.syspath_prepend(str(SERVICES / service))
    return importlib.import_module("app.api")


def test_two_tier_smoke_and_partial_catalog_failure(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(SERVICES))
    monkeypatch.delenv("APPLICATIONINSIGHTS_CONNECTION_STRING", raising=False)
    monkeypatch.setenv("SEED_SAMPLE_DATA", "true")
    catalog_app = load_api("catalog", monkeypatch, tmp_path).create_app()
    inventory_api = load_api("inventory", monkeypatch, tmp_path)
    catalog_client = importlib.import_module("app.catalog_client").CatalogClient()
    inventory_app = inventory_api.create_app(catalog=catalog_client)
    with TestClient(catalog_app) as catalog, TestClient(inventory_app) as inventory:
        catalog_client._session = catalog
        assert catalog.get("/readyz").status_code == 200
        assert len(catalog.get("/products").json()) == 5
        assert inventory.get("/stock/SKU-1001").json()["on_hand"] == 120
        response = inventory.post("/stock/SKU-1001/adjustments", json={"delta": -20, "reason": "smoke"})
        assert response.status_code == 201
        assert response.json()["on_hand_after"] == 100
        assert inventory.post("/stock/SKU-9999/adjustments", json={"delta": 1, "reason": "smoke"}).status_code == 404
        assert inventory.post("/stock/SKU-1004/adjustments", json={"delta": -1, "reason": "smoke"}).status_code == 409

        class UnavailableSession:
            def get(self, *args, **kwargs):
                raise requests.ConnectionError("Catalog disconnected")

        catalog_client._session = UnavailableSession()
        assert inventory.post("/stock/SKU-1001/adjustments", json={"delta": 1, "reason": "smoke"}).status_code == 503
        assert inventory.get("/stock/SKU-1001").json()["on_hand"] == 100
        assert inventory.get("/readyz").status_code == 200
