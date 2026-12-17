from pydantic_ai.models.groq import GroqModel
from pydantic_ai.providers.groq import GroqProvider

from app.core.config import Settings


class GroqNotConfigured(Exception):
    pass


def groq_model(settings: Settings, model_name: str) -> GroqModel:
    if settings.groq_api_key is None:
        raise GroqNotConfigured("Set GROQ_API_KEY")
    provider = GroqProvider(api_key=settings.groq_api_key.get_secret_value())
    return GroqModel(model_name, provider=provider)
