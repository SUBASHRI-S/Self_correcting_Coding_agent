"""The steps shared by all agents: ask for a tool, read the result, go on."""

import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    SystemMessage,
    ToolCall,
    ToolMessage,
)
from langchain_core.tools import BaseTool, StructuredTool

from app.sandbox.docker import SandboxError


@dataclass(frozen=True)
class ToolRun:
    model_calls: int
    used: tuple[str, ...] = ()  # names of the tools that were used
    error: str = ""
    fatal: bool = False  # the model or Docker cannot be used, so stop the run
    repeated: bool = False  # one action was asked for three times in a row


def _use(tools: dict[str, BaseTool], call: ToolCall) -> str:
    tool = tools.get(call["name"])
    if tool is None:
        return f"error: there is no tool called {call['name']}"
    try:
        return str(tool.invoke(call["args"]))
    except SandboxError:
        raise
    except Exception as error:  # bad arguments go back to the model
        return f"error: {error}"


def run_tools(
    model: BaseChatModel,
    methods: Sequence[Callable[..., str]],
    *,
    system: str,
    prompt: str,
    max_calls: int,
    on_step: Callable[[str], object] | None = None,
    finished: Callable[[], bool] | None = None,
) -> ToolRun:
    """Let the model work until it stops asking, finishes or reaches the limit."""
    built = [StructuredTool.from_function(method) for method in methods]
    tools: dict[str, BaseTool] = {tool.name: tool for tool in built}
    calls = 0
    used: list[str] = []
    last_action = ""
    same = 0
    repeated = False
    messages: list[BaseMessage] = [SystemMessage(system), HumanMessage(prompt)]
    try:
        bound = model.bind_tools(list(tools.values()))
        while calls < max_calls:
            calls += 1
            answer = bound.invoke(messages)
            messages.append(answer)
            if not answer.tool_calls:
                break
            for call in answer.tool_calls:
                if on_step:
                    path = call["args"].get("path", "")
                    on_step(f"  step {calls}: {call['name']} {path}")
                action = call["name"] + json.dumps(call["args"], sort_keys=True)
                same = same + 1 if action == last_action else 1
                last_action = action
                repeated = repeated or same >= 3
                result = _use(tools, call)
                if not result.startswith("error:"):
                    used.append(call["name"])
                messages.append(
                    ToolMessage(content=result, tool_call_id=call["id"] or "")
                )
            if finished and finished():
                break
    except SandboxError as error:
        return ToolRun(calls, tuple(used), f"Docker problem: {error}", fatal=True)
    except Exception as error:  # each provider raises its own error types
        return ToolRun(calls, tuple(used), f"model error: {error}", fatal=True)
    return ToolRun(calls, tuple(used), repeated=repeated)
