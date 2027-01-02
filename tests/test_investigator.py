"""The Investigator, Diagnoser and approval step with a scripted model."""

from pathlib import Path

import pytest
from langchain_core.messages import AIMessage
from typer.testing import CliRunner

from app.agents.diagnoser import Diagnoser
from app.agents.fake import scripted_tool_model, tool_request
from app.agents.investigator import Investigation, investigate
from app.cli import main
from app.domain.checks import CommandResult
from app.sandbox.docker import Limits
from app.sandbox.workspace import Workspace
from app.tools.files import FileTools

BROKEN = "def double(x):\n    return x\n"
FIXED = "def double(x):\n    return x * 2\n"
TEST = "from code import double\n\n\ndef test_double():\n    assert double(2) == 4\n"


class Runner:
    """The new test and the full check fail until code.py doubles."""

    def __init__(self, work: Path) -> None:
        self.work = work

    def run(self, command: str, *, network: bool = False) -> CommandResult:
        fixed = "x * 2" in (self.work / "code.py").read_text(encoding="utf-8")
        has_test = (self.work / "test_double.py").exists()
        good = network or fixed or not has_test
        return CommandResult(command=command, exit_code=0 if good else 1, output="")


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "project"
    folder.mkdir()
    (folder / "code.py").write_text(BROKEN, encoding="utf-8")
    return folder


def finding(path: str = "test_double.py") -> AIMessage:
    return tool_request(
        "report_finding",
        claim="double returns x",
        evidence="code.py",
        test_path=path,
        test_content=TEST,
    )


def look() -> AIMessage:
    return tool_request("read_file", path="code.py")


def run_investigation(work: Path, *messages: AIMessage) -> Investigation:
    runner = Runner(work)
    return investigate(
        model=scripted_tool_model(*messages),
        files=FileTools(work, runner),
        runner=runner,
        goal="double is wrong",
        check="pytest -q",
        reset=lambda: None,
        attempts=1,
        max_calls=10,
    )


def test_finding_with_a_failing_test(work: Path) -> None:
    result = run_investigation(work, look(), finding())

    assert result.finding is not None
    assert result.model_calls == 2
    assert not (work / "test_double.py").exists()


def test_report_without_looking_is_rejected(work: Path) -> None:
    result = run_investigation(work, finding())

    assert result.finding is None
    assert "look" in result.error


@pytest.mark.parametrize(
    "path", ["code.py", "../test_out.py", "test_a.py; rm x.py"]
)
def test_bad_test_path_is_rejected(work: Path, path: str) -> None:
    result = run_investigation(work, look(), finding(path))

    assert result.finding is None
    assert (work / "code.py").read_text(encoding="utf-8") == BROKEN
    assert not (work.parent / "test_out.py").exists()


def test_test_that_passes_is_rejected(work: Path) -> None:
    (work / "code.py").write_text(FIXED, encoding="utf-8")

    result = run_investigation(work, look(), finding())

    assert result.finding is None
    assert "must fail" in result.error


def idea(approach: str) -> AIMessage:
    return tool_request(
        "propose_idea", cause="c", evidence="e", new_approach=approach
    )


def test_diagnoser_refuses_a_repeated_idea(work: Path) -> None:
    model = scripted_tool_model(idea("Multiply  by 2"), idea("add x to x"))
    diagnoser = Diagnoser(model, FileTools(work, Runner(work)))

    result = diagnoser.diagnose("t", "failed", ["multiply by 2"], max_calls=5)

    assert result.idea is not None
    assert result.idea.approach == "add x to x"
    assert result.model_calls == 2


@pytest.mark.parametrize(("answer", "exit_code"), [("y\n", 0), ("\n", 1)])
def test_run_asks_before_adding_the_test(
    tmp_path: Path,
    work: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: str,
    exit_code: int,
) -> None:
    class FakeSandbox(Runner):
        def __init__(self, workspace: Workspace, image: str, limits: Limits) -> None:
            super().__init__(workspace.repo)

    model = scripted_tool_model(
        look(),
        finding(),
        tool_request("write_file", path="code.py", content=FIXED),
        AIMessage(content="done"),
    )
    monkeypatch.setattr(main, "DockerSandbox", FakeSandbox)
    monkeypatch.setattr(main, "create_model", lambda settings: model)
    monkeypatch.chdir(tmp_path)

    result = CliRunner().invoke(
        main.app,
        ["run", str(work), "--goal", "bug", "--check", "pytest", "--investigate"],
        input=answer,
    )

    assert result.exit_code == exit_code, result.output
    assert "Add this test" in result.output
    assert not (work / "test_double.py").exists()
    patches = list((tmp_path / "runs").glob("*/changes.patch"))
    if exit_code:
        assert patches == []
    else:
        patch = patches[0].read_text(encoding="utf-8")
        assert "test_double.py" in patch
        assert "x * 2" in patch


def test_taken_name_gets_a_new_one(work: Path) -> None:
    (work / "test_old.py").write_text("keep me", encoding="utf-8")

    class OldAndNew(Runner):
        def run(self, command: str, *, network: bool = False) -> CommandResult:
            has_test = (self.work / "test_old_bug1.py").exists()
            return CommandResult(
                command=command, exit_code=1 if has_test else 0, output=""
            )

    runner = OldAndNew(work)
    result = investigate(
        model=scripted_tool_model(look(), finding("test_old.py")),
        files=FileTools(work, runner),
        runner=runner,
        goal="double is wrong",
        check="pytest -q",
        reset=lambda: None,
        attempts=1,
        max_calls=10,
    )

    assert result.finding is not None
    assert result.finding.test_path == "test_old_bug1.py"
    assert (work / "test_old.py").read_text(encoding="utf-8") == "keep me"
