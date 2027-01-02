"""The Builder and the `run` command with a scripted model. No live calls."""

import re
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from app.agents.builder import ToolBuilder
from app.agents.fake import scripted_tool_model, tool_request
from app.cli import main
from app.domain.checks import CommandResult
from app.sandbox.docker import Limits, SandboxError
from app.sandbox.workspace import Workspace
from app.tools.files import FileTools

FIXED = "def add(a, b):\n    return a + b\n"
BROKEN = "def add(a, b):\n    return a - b\n"


class CalcRunner:
    """Passes when calc.py adds."""

    def __init__(self, work: Path) -> None:
        self.work = work

    def run(self, command: str, *, network: bool = False) -> CommandResult:
        good = network or "a + b" in (self.work / "calc.py").read_text("utf-8")
        return CommandResult(command=command, exit_code=0 if good else 1, output="")


class BrokenDocker:
    def run(self, command: str, *, network: bool = False) -> CommandResult:
        raise SandboxError("not running")


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "calc.py").write_text(BROKEN, encoding="utf-8")
    return folder


def test_builder_uses_tools(work: Path) -> None:
    model = scripted_tool_model(
        tool_request("read_file", path="calc.py"),
        tool_request("write_file", path="calc.py", content=FIXED),
        AIMessage(content="done"),
    )
    steps: list[str] = []
    builder = ToolBuilder(
        model, FileTools(work, CalcRunner(work)), on_step=steps.append
    )

    result = builder.build("fix add", max_calls=10)

    assert (result.model_calls, result.error) == (3, "")
    assert "a + b" in (work / "calc.py").read_text(encoding="utf-8")
    assert len(steps) == 2


def test_step_limit(work: Path) -> None:
    model = scripted_tool_model(tool_request("list_files"))
    builder = ToolBuilder(model, FileTools(work, CalcRunner(work)))

    assert builder.build("fix add", max_calls=4).model_calls == 4


@pytest.mark.parametrize(
    "request_",
    [
        tool_request("delete_everything"),
        tool_request("read_file"),
        tool_request("read_file", path="../outside"),
    ],
)
def test_bad_tool_request_does_not_stop_the_builder(
    work: Path, request_: AIMessage
) -> None:
    model = scripted_tool_model(request_, AIMessage(content="done"))
    builder = ToolBuilder(model, FileTools(work, CalcRunner(work)))

    result = builder.build("fix add", max_calls=5)

    assert (result.model_calls, result.error) == (2, "")


def test_docker_problem_is_fatal(work: Path) -> None:
    model = scripted_tool_model(tool_request("run_command", command="x"))
    builder = ToolBuilder(model, FileTools(work, BrokenDocker()))

    result = builder.build("fix add", max_calls=5)

    assert result.fatal
    assert "Docker" in result.error


@pytest.mark.parametrize(
    ("content", "exit_code", "status"),
    [(FIXED, 0, "done"), (BROKEN, 1, "stopped")],
)
def test_run_command_saves_a_patch(
    tmp_path: Path,
    work: Path,
    monkeypatch: pytest.MonkeyPatch,
    content: str,
    exit_code: int,
    status: str,
) -> None:
    class FakeSandbox(CalcRunner):
        def __init__(self, workspace: Workspace, image: str, limits: Limits) -> None:
            super().__init__(workspace.repo)

    model = scripted_tool_model(
        tool_request("write_file", path="calc.py", content=content),
        AIMessage(content="done"),
    )
    monkeypatch.setattr(main, "DockerSandbox", FakeSandbox)
    monkeypatch.setattr(main, "create_model", lambda settings: model)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        main.app, ["run", str(work), "--goal", "fix add", "--check", "pytest -q"]
    )

    assert result.exit_code == exit_code, result.output
    assert f"Result: {status}" in result.output
    assert (work / "calc.py").read_text(encoding="utf-8") == BROKEN
    found = re.findall(r"^Changes: (.+)$", result.output, re.MULTILINE)
    patch = Path(found[0]).read_text(encoding="utf-8")
    assert ("+    return a + b" in patch) is (status == "done")


def test_run_without_a_check(work: Path) -> None:
    result = CliRunner().invoke(main.app, ["run", str(work), "--goal", "fix add"])

    assert result.exit_code == 2
    assert "--check" in result.output


def test_run_with_a_missing_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        main.app,
        ["run", str(tmp_path / "none"), "--goal", "x", "--check", "pytest"],
    )

    assert result.exit_code == 2
    assert "not found" in result.output
