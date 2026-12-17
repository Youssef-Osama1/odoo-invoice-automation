import httpx
import pytest

from app.clients.odoo import OdooError
from tests.odoo_fakes import InMemoryOdoo


def test_fake_creates_reads_writes_and_unlinks():
    fake = InMemoryOdoo({"account.move": [{"id": 3, "ref": "OLD"}]})
    odoo = fake.client()

    new_id = odoo.create("account.move", {"ref": "NEW", "state": "draft"})
    odoo.call("account.move", "write", ids=[new_id], vals={"state": "posted"})

    assert new_id == 4
    assert odoo.read("account.move", [new_id], ["ref", "state"]) == [
        {"id": 4, "ref": "NEW", "state": "posted"}
    ]
    odoo.call("account.move", "unlink", ids=[3])
    assert odoo.search_read("account.move", [], ["ref"]) == [{"id": 4, "ref": "NEW"}]


def test_fake_supports_not_in():
    fake = InMemoryOdoo(
        {"account.move": [{"id": 1, "state": "cancel"}, {"id": 2, "state": "draft"}]}
    )

    rows = fake.client().search_read("account.move", [("state", "not in", ["cancel"])], [])

    assert rows == [{"id": 2}]


def test_fake_runs_custom_methods_and_records_calls():
    fake = InMemoryOdoo()
    fake.methods["account.move/action_post"] = lambda body: body["ids"]

    assert fake.client().call("account.move", "action_post", ids=[9]) == [9]
    assert fake.called("account.move/action_post") == [{"ids": [9]}]


def test_fake_unknown_method_is_an_odoo_error():
    with pytest.raises(OdooError):
        InMemoryOdoo().client().call("account.move", "button_draft", ids=[1])


def test_fake_failures_happen_once_then_the_call_works():
    fake = InMemoryOdoo({"res.partner": [{"id": 1}]})
    fake.fail("res.partner/search_read", httpx.ConnectError("down"))
    odoo = fake.client()

    with pytest.raises(httpx.ConnectError):
        odoo.search_read("res.partner", [], [])
    assert odoo.search_read("res.partner", [], []) == [{"id": 1}]
