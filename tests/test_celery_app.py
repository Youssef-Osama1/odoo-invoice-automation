from app.core.config import get_settings
from app.worker.celery_app import celery_app


def test_broker_is_redis_from_settings():
    assert celery_app.conf.broker_url == get_settings().redis_url


def test_tasks_are_acked_after_they_finish():
    assert celery_app.conf.task_acks_late is True
    assert celery_app.conf.task_reject_on_worker_lost is True
    assert celery_app.conf.worker_prefetch_multiplier == 1


def test_only_json_is_accepted():
    assert celery_app.conf.task_serializer == "json"
    assert celery_app.conf.accept_content == ["json"]


def test_publishing_fails_fast_when_redis_is_down():
    assert celery_app.conf.broker_connection_timeout == 2
    assert celery_app.conf.task_publish_retry_policy["max_retries"] == 1
