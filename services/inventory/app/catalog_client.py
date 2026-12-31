import os
from urllib.parse import quote

import requests


class CatalogUnavailable(Exception):
    pass


class CatalogClient:
    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None):
        self._base_url = (base_url or os.getenv("CATALOG_URL", "http://catalog-api")).rstrip("/")
        self._timeout = timeout_seconds or float(os.getenv("CATALOG_TIMEOUT_SECONDS", "2"))
        self._session = requests.Session()

    def get_product(self, sku: str) -> dict | None:
        """Return the product, None if Catalog doesn't know the SKU, or raise CatalogUnavailable."""
        try:
            response = self._session.get(f"{self._base_url}/products/{quote(sku)}", timeout=self._timeout)
        except requests.RequestException as exc:
            raise CatalogUnavailable(str(exc)) from exc
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise CatalogUnavailable(f"Catalog API returned HTTP {response.status_code}")
        return response.json()
