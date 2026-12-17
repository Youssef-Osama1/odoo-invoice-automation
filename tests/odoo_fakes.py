import json
import operator
from collections.abc import Callable
from typing import Any

import httpx

from app.clients.odoo import OdooClient

OPERATORS = {
    "=": operator.eq,
    "!=": operator.ne,
    ">": operator.gt,
    "in": lambda value, options: value in options,
    "not in": lambda value, options: value not in options,
}

Method = Callable[[dict], Any]


def field_value(record: dict, field: str) -> Any:
    value = record.get(field, False)
    is_many2one = isinstance(value, list) and len(value) == 2 and isinstance(value[1], str)
    return value[0] if is_many2one else value


class InMemoryOdoo:
    def __init__(self, records: dict[str, list[dict]] | None = None) -> None:
        self.records = records or {}
        self.calls: list[tuple[str, dict]] = []
        self.methods: dict[str, Method] = {}
        self.failures: dict[str, list[httpx.Response | Exception]] = {}

    def fail(self, key: str, *outcomes: httpx.Response | Exception) -> None:
        self.failures.setdefault(key, []).extend(outcomes)

    def find(self, model: str, record_id: int) -> dict:
        return next(r for r in self.records.get(model, []) if r["id"] == record_id)

    def select(self, model: str, domain: list) -> list[dict]:
        return [
            record
            for record in self.records.get(model, [])
            if all(OPERATORS[op](field_value(record, f), v) for f, op, v in domain)
        ]

    def project(self, rows: list[dict], fields: list[str]) -> list[dict]:
        return [{"id": r["id"], **{f: r.get(f, False) for f in fields}} for r in rows]

    def create(self, model: str, vals_list: list[dict]) -> list[int]:
        rows = self.records.setdefault(model, [])
        ids = []
        for vals in vals_list:
            record_id = max((r["id"] for r in rows), default=0) + 1
            rows.append({**vals, "id": record_id})
            ids.append(record_id)
        return ids

    def dispatch(self, key: str, model: str, method: str, body: dict) -> Any:
        if key in self.methods:
            return self.methods[key](body)
        if method == "search_read":
            rows = self.project(self.select(model, body["domain"]), body["fields"])
            return rows[: body.get("limit")]
        if method == "create":
            return self.create(model, body["vals_list"])
        if method == "read":
            rows = [self.find(model, record_id) for record_id in body["ids"]]
            return self.project(rows, body["fields"])
        if method == "write":
            for record_id in body["ids"]:
                self.find(model, record_id).update(body["vals"])
            return True
        if method == "unlink":
            self.records[model] = [r for r in self.records[model] if r["id"] not in body["ids"]]
            return True
        raise LookupError(f"unexpected {key}")

    def handler(self, request: httpx.Request) -> httpx.Response:
        model, method = request.url.path.removeprefix("/json/2/").split("/")
        key = f"{model}/{method}"
        body = json.loads(request.content)
        self.calls.append((key, body))
        if self.failures.get(key):
            outcome = self.failures[key].pop(0)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome
        try:
            result = self.dispatch(key, model, method, body)
        except LookupError as error:
            return httpx.Response(404, json={"message": str(error)})
        return httpx.Response(200, json=result)

    def client(self) -> OdooClient:
        transport = httpx.MockTransport(self.handler)
        return OdooClient(httpx.Client(base_url="http://odoo.test", transport=transport))

    def called(self, key: str) -> list[dict]:
        return [body for call, body in self.calls if call == key]
