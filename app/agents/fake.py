"""A scripted model for tests. It makes no network calls."""

import json

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import FakeListChatModel


def edit_reply(files: dict[str, str | None]) -> str:
    return json.dumps({"files": files})


def scripted_model(*replies: str) -> BaseChatModel:
    """Return the replies one by one."""
    return FakeListChatModel(responses=list(replies))
