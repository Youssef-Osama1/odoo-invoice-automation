from celery import Celery

from app.core.config import get_settings

celery_app = Celery(
    "invoice_automation",
    broker=get_settings().redis_url,
    include=["app.worker.tasks", "app.worker.posting"],
)
celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    task_acks_late=True,
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,
    timezone="UTC",
    broker_connection_timeout=2,
    task_publish_retry_policy={"max_retries": 1, "interval_start": 0, "interval_step": 0.5},
)
