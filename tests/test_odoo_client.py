import json

import httpx
import pytest
from pydantic import SecretStr

from app.clients import odoo as odoo_module
from app.clients.odoo import OdooClient, OdooError, build_odoo_client
from app.core.config import Settings

BASE_URL = "http://odoo.test"


def make_client(handler) -> OdooClient:
    http = httpx.Client(base_url=BASE_URL, transport=httpx.MockTransport(handler))
    return OdooClient(http)


def recording_handler(requests: list, payload, status_code: int = 200):
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(status_code, json=payload)

    return handler


def test_call_posts_to_json2_model_method_path():
    requests = []
    client = make_client(recording_handler(requests, [1, 2]))

    client.call("res.partner", "search", domain=[])

    assert requests[0].method == "POST"
    assert requests[0].url == f"{BASE_URL}/json/2/res.partner/search"


def test_call_sends_params_as_json_body():
    requests = []
    client = make_client(recording_handler(requests, 7))

    client.call("res.partner", "create", vals_list=[{"name": "Vendor"}])

    assert json.loads(requests[0].content) == {"vals_list": [{"name": "Vendor"}]}


def test_call_returns_parsed_json():
    client = make_client(recording_handler([], [{"id": 1, "name": "Vendor"}]))

    assert client.call("res.partner", "read", ids=[1]) == [{"id": 1, "name": "Vendor"}]


def test_call_keeps_odoo_false_values_untouched():
    client = make_client(recording_handler([], [{"id": 1, "vat": False}]))

    result = client.call("res.partner", "read", ids=[1])

    assert result[0]["vat"] is False


@pytest.mark.parametrize("status_code", [400, 401, 404, 422, 500])
def test_call_raises_odoo_error_on_http_error(status_code):
    client = make_client(recording_handler([], {"message": "boom"}, status_code))

    with pytest.raises(OdooError, match=f"res.partner.search failed \\({status_code}\\)"):
        client.call("res.partner", "search", domain=[])


def test_odoo_error_keeps_the_message_and_drops_the_traceback():
    payload = {"message": "Access Denied", "debug": "Traceback (most recent call last): ..."}
    client = make_client(recording_handler([], payload, 403))

    with pytest.raises(OdooError) as raised:
        client.call("res.partner", "search", domain=[])

    assert str(raised.value) == "res.partner.search failed (403): Access Denied"


def test_odoo_error_without_json_keeps_the_body_text():
    client = make_client(lambda request: httpx.Response(502, text="Bad Gateway"))

    with pytest.raises(OdooError, match=r"\(502\): Bad Gateway$"):
        client.call("res.partner", "search", domain=[])


def test_odoo_error_with_json_but_no_message_keeps_the_body_text():
    client = make_client(recording_handler([], ["unexpected"], 500))

    with pytest.raises(OdooError, match=r'\["unexpected"\]'):
        client.call("res.partner", "search", domain=[])


def test_search_read_sends_domain_and_fields():
    requests = []
    client = make_client(recording_handler(requests, []))

    client.search_read("res.partner", [("supplier_rank", ">", 0)], ["name", "vat"])

    assert requests[0].url == f"{BASE_URL}/json/2/res.partner/search_read"
    assert json.loads(requests[0].content) == {
        "domain": [["supplier_rank", ">", 0]],
        "fields": ["name", "vat"],
    }


def test_search_read_omits_limit_when_not_given():
    requests = []
    client = make_client(recording_handler(requests, []))

    client.search_read("res.partner", [], ["name"])

    assert "limit" not in json.loads(requests[0].content)


def test_search_read_sends_limit_when_given():
    requests = []
    client = make_client(recording_handler(requests, []))

    client.search_read("res.partner", [], ["name"], limit=5)

    assert json.loads(requests[0].content)["limit"] == 5


def test_search_read_returns_records():
    records = [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]
    client = make_client(recording_handler([], records))

    assert client.search_read("res.partner", [], ["name"]) == records


@pytest.fixture
def odoo_settings(monkeypatch) -> Settings:
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://user:pass@127.0.0.1:5434/app",
        odoo_url="http://odoo.example:8069",
        odoo_db="company",
        odoo_api_key="secret-key",
        jwt_secret="j" * 40,
    )
    monkeypatch.setattr(odoo_module, "get_settings", lambda: settings)
    return settings


def test_build_odoo_client_uses_settings(odoo_settings):
    client = build_odoo_client()
    http = client._http

    assert str(http.base_url) == "http://odoo.example:8069"
    assert http.headers["Authorization"] == "bearer secret-key"
    assert http.headers["X-Odoo-Database"] == "company"


def test_build_odoo_client_sets_a_timeout(odoo_settings):
    client = build_odoo_client()

    assert client._http.timeout.read == 30


def test_build_odoo_client_uses_given_api_key(odoo_settings):
    client = build_odoo_client(api_key=SecretStr("admin-key"))

    assert client._http.headers["Authorization"] == "bearer admin-key"


def test_build_odoo_client_keeps_base_url_and_database_with_given_key(odoo_settings):
    client = build_odoo_client(api_key=SecretStr("admin-key"))

    assert str(client._http.base_url) == "http://odoo.example:8069"
    assert client._http.headers["X-Odoo-Database"] == "company"


def test_create_sends_one_record_and_returns_its_id():
    requests = []
    client = make_client(recording_handler(requests, [42]))

    assert client.create("account.move", {"ref": "INV-1"}) == 42
    assert requests[0].url == f"{BASE_URL}/json/2/account.move/create"
    assert json.loads(requests[0].content) == {"vals_list": [{"ref": "INV-1"}]}


def test_read_sends_ids_and_fields():
    requests = []
    client = make_client(recording_handler(requests, [{"id": 42, "state": "draft"}]))

    assert client.read("account.move", [42], ["state"]) == [{"id": 42, "state": "draft"}]
    assert json.loads(requests[0].content) == {"ids": [42], "fields": ["state"]}
