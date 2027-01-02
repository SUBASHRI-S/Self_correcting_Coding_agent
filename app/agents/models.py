"""Create the chat model named in the settings."""

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_ollama import ChatOllama

from app.core.config import Provider, Settings

CONTEXT_TOKENS = 16_384  # Ollama's default is too small for reading code


class ModelError(Exception):
    """The chosen model cannot be used."""


def create_model(settings: Settings) -> BaseChatModel:
    if settings.provider is not Provider.OLLAMA:
        raise ModelError("Only the ollama provider is built so far")
    return ChatOllama(
        model=settings.models.strong,
        temperature=0,
        reasoning=False,  # thinking is very slow without a graphics card
        num_ctx=CONTEXT_TOKENS,
        client_kwargs={"timeout": settings.command_timeout_seconds},
    )
