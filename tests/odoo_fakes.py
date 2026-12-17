import json
import operator
from typing import Any

import httpx

from app.clients.odoo import OdooClient

OPERATORS = {
    "=": operator.eq,
    "!=": operator.ne,
    ">": operator.gt,
    "in": lambda value, options: value in options,
}


def field_value(record: dict, field: str) -> Any:
    value = record.get(field, False)
    is_many2one = isinstance(value, list) and len(value) == 2 and isinstance(value[1], str)
    return value[0] if is_many2one else value


class InMemoryOdoo:
    def __init__(self, records: dict[str, list[dict]] | None = None) -> None:
        self.records = records or {}
        self.calls: list[tuple[str, dict]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        model, method = request.url.path.removeprefix("/json/2/").split("/")
        body = json.loads(request.content)
        self.calls.append((f"{model}/{method}", body))
        if method != "search_read":
            return httpx.Response(404, json={"message": f"unexpected {model}/{method}"})
        rows = [
            record
            for record in self.records.get(model, [])
            if all(OPERATORS[op](field_value(record, f), v) for f, op, v in body["domain"])
        ]
        fields = body["fields"]
        result = [{"id": r["id"], **{f: r.get(f, False) for f in fields}} for r in rows]
        return httpx.Response(200, json=result[: body.get("limit")])

    def client(self) -> OdooClient:
        transport = httpx.MockTransport(self.handler)
        return OdooClient(httpx.Client(base_url="http://odoo.test", transport=transport))
