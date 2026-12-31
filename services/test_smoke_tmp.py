import importlib
import os
import sys

import requests
from fastapi.testclient import TestClient

SERVICES = os.path.dirname(os.path.abspath(__file__))


def load_main(svc, monkeypatch, tmp_path):
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / svc}.db")
    monkeypatch.setenv("OTEL_SERVICE_NAME", f"{svc}-api")
    for name in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[name]
    sys.path.insert(0, os.path.join(SERVICES, svc))
    try:
        return importlib.import_module("app.main")
    finally:
        sys.path.pop(0)


def test_smoke(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv(
        "APPLICATIONINSIGHTS_CONNECTION_STRING",
        "InstrumentationKey=00000000-0000-0000-0000-000000000000;IngestionEndpoint=https://localhost.invalid/",
    )
    monkeypatch.setenv("CATALOG_URL", "http://catalog-api")
    catalog_main = load_main("catalog", monkeypatch, tmp_path)
    inventory_main = load_main("inventory", monkeypatch, tmp_path)

    from opentelemetry import trace

    out = [f"tracer provider {type(trace.get_tracer_provider()).__name__}",
           f"fastapi instrumented {getattr(inventory_main.app, '_is_instrumented_by_opentelemetry', False)}"]

    with TestClient(catalog_main.app) as catalog, TestClient(inventory_main.app) as inventory:
        route = next(r for r in inventory_main.app.routes if getattr(r, "path", "") == "/stock/{sku}/adjustments" and "POST" in r.methods)
        cc = next(c.cell_contents for c in route.endpoint.__closure__ if type(c.cell_contents).__name__ == "CatalogClient")
        cc._session = catalog

        adj = lambda sku, d: inventory.post(f"/stock/{sku}/adjustments", json={"delta": d, "reason": "smoke"})
        out.append(f"catalog readyz {catalog.get('/readyz').status_code}")
        out.append(f"products {len(catalog.get('/products').json())}")
        out.append(f"stock SKU-1001 {inventory.get('/stock/SKU-1001').json()['on_hand']}")
        r = adj("SKU-1001", -20)
        out.append(f"adjust -20 {r.status_code} {r.json().get('on_hand_after')}")
        out.append(f"unknown sku {adj('SKU-9999', 1).status_code}")
        out.append(f"oversell {adj('SKU-1004', -1).status_code}")

        cc._session = requests.Session()
        cc._base_url = "http://127.0.0.1:1"
        r = adj("SKU-1001", 1)
        out.append(f"catalog down -> adjust {r.status_code} {r.json()}")
        out.append(f"catalog down -> read {inventory.get('/stock/SKU-1001').status_code}")
        out.append(f"catalog down -> inventory readyz {inventory.get('/readyz').status_code}")

    with capsys.disabled():
        print("\n" + "\n".join(out))
