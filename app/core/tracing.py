import logging

from langfuse import Langfuse
from pydantic_ai import Agent

from app.core.config import Settings

logger = logging.getLogger(__name__)

_client: Langfuse | None = None


def setup_tracing(settings: Settings, environment: str | None = None) -> Langfuse | None:
    global _client
    if _client is not None:
        return _client
    if not (settings.langfuse_public_key and settings.langfuse_secret_key):
        logger.info("Langfuse keys are not set, tracing is off")
        return None
    _client = Langfuse(
        public_key=settings.langfuse_public_key,
        secret_key=settings.langfuse_secret_key.get_secret_value(),
        base_url=settings.langfuse_base_url,
        environment=environment or settings.environment,
    )
    Agent.instrument_all()
    logger.info("Tracing AI calls to Langfuse")
    return _client


def flush_tracing() -> None:
    if _client is not None:
        _client.flush()
