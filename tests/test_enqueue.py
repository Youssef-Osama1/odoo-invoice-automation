import logging

from app.worker import enqueue
from app.worker.enqueue import enqueue_invoice, enqueue_posting


class FakeTask:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.sent: list[int] = []

    def delay(self, invoice_id: int) -> None:
        if self.error is not None:
            raise self.error
        self.sent.append(invoice_id)


def test_enqueue_sends_the_invoice_id(monkeypatch):
    task = FakeTask()
    monkeypatch.setattr(enqueue, "process_invoice", task)

    assert enqueue_invoice(7) is True
    assert task.sent == [7]


def test_broker_failure_is_logged_not_raised(monkeypatch, caplog):
    monkeypatch.setattr(enqueue, "process_invoice", FakeTask(ConnectionError("Redis is down")))

    with caplog.at_level(logging.ERROR, logger="app.worker.enqueue"):
        assert enqueue_invoice(7) is False

    assert "Could not queue invoice 7" in caplog.text


def test_enqueue_posting_sends_the_invoice_id(monkeypatch):
    task = FakeTask()
    monkeypatch.setattr(enqueue, "post_invoice", task)

    assert enqueue_posting(9) is True
    assert task.sent == [9]


def test_posting_broker_failure_is_logged_not_raised(monkeypatch, caplog):
    monkeypatch.setattr(enqueue, "post_invoice", FakeTask(ConnectionError("Redis is down")))

    with caplog.at_level(logging.ERROR, logger="app.worker.enqueue"):
        assert enqueue_posting(9) is False

    assert "Could not queue posting of invoice 9" in caplog.text
