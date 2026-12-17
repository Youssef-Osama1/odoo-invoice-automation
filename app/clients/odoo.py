from typing import Any

import httpx
from pydantic import SecretStr

from app.core.config import get_settings


class OdooError(Exception):
    pass


def error_message(response: httpx.Response) -> str:
    try:
        body = response.json()
    except ValueError:
        return response.text
    if isinstance(body, dict) and body.get("message"):
        return body["message"]
    return response.text


class OdooClient:
    def __init__(self, http: httpx.Client) -> None:
        self._http = http

    def close(self) -> None:
        self._http.close()

    def call(self, model: str, method: str, **params: Any) -> Any:
        response = self._http.post(f"/json/2/{model}/{method}", json=params)
        if response.is_error:
            raise OdooError(
                f"{model}.{method} failed ({response.status_code}): {error_message(response)}"
            )
        return response.json()

    def search_read(
        self,
        model: str,
        domain: list,
        fields: list[str],
        limit: int | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"domain": domain, "fields": fields}
        if limit is not None:
            params["limit"] = limit
        return self.call(model, "search_read", **params)

    def create(self, model: str, vals: dict[str, Any]) -> int:
        return self.call(model, "create", vals_list=[vals])[0]

    def read(self, model: str, ids: list[int], fields: list[str]) -> list[dict[str, Any]]:
        return self.call(model, "read", ids=ids, fields=fields)


def build_odoo_client(api_key: SecretStr | None = None) -> OdooClient:
    settings = get_settings()
    key = api_key or settings.odoo_api_key
    http = httpx.Client(
        base_url=settings.odoo_url,
        headers={
            "Authorization": f"bearer {key.get_secret_value()}",
            "X-Odoo-Database": settings.odoo_db,
        },
        timeout=30,
    )
    return OdooClient(http)
