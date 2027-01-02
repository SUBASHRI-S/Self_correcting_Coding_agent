"""A scripted model for tests. It makes no network calls."""

import json
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.language_models.fake_chat_models import (
    FakeListChatModel,
    FakeMessagesListChatModel,
)
from langchain_core.messages import AIMessage, BaseMessage


def edit_reply(files: dict[str, str | None]) -> str:
    return json.dumps({"files": files})


def scripted_model(*replies: str) -> BaseChatModel:
    """Return the replies one by one."""
    return FakeListChatModel(responses=list(replies))


class ScriptedToolModel(FakeMessagesListChatModel):
    """A scripted model that accepts tools."""

    def bind_tools(
        self, tools: Any, *, tool_choice: Any = None, **kwargs: Any
    ) -> Any:
        return self


def tool_request(name: str, **args: Any) -> AIMessage:
    call = {"name": name, "args": args, "id": f"call-{name}", "type": "tool_call"}
    return AIMessage(content="", tool_calls=[call])


def scripted_tool_model(*messages: BaseMessage) -> BaseChatModel:
    return ScriptedToolModel(responses=list(messages))
