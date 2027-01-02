"""Stuck cases: each rule, and the loop climbing the levels. No live calls."""

import re
from collections.abc import Callable
from pathlib import Path

import pytest
from langchain_core.messages import AIMessage

from app.agents.builder import BuildResult
from app.agents.fake import scripted_tool_model, tool_request
from app.agents.planner import Planner
from app.agents.tool_loop import run_tools
from app.domain.checks import CommandResult
from app.domain.run import RunReport, Task
from app.domain.stuck import Ladder, error_signature, record_failure
from app.graph.loop import run_loop
from app.memory.audit import AuditLog
from app.tools.files import FileTools
from app.tools.git import Checkpoints


def fail(
    ladder: Ladder,
    signature: str = "s",
    tree: str = "t",
    unchanged: bool = False,
    repeated: bool = False,
) -> tuple[Ladder, str]:
    return record_failure(
        ladder,
        signature=signature,
        tree=tree,
        unchanged=unchanged,
        repeated_action=repeated,
        max_attempts=3,
    )


def test_one_failure_is_not_stuck() -> None:
    ladder, reason = fail(Ladder())

    assert (ladder.level, reason) == (0, "")


@pytest.mark.parametrize(
    ("second", "expected"),
    [
        ({"signature": "s", "tree": "u"}, "same error"),
        ({"signature": "x", "tree": "t"}, "earlier change"),
        ({"signature": "x", "tree": "u", "unchanged": True}, "changed nothing"),
        ({"signature": "x", "tree": "u", "repeated": True}, "three times"),
    ],
)
def test_each_stuck_sign(second: dict[str, object], expected: str) -> None:
    ladder, _ = fail(Ladder())

    ladder, reason = fail(ladder, **second)  # type: ignore[arg-type]

    assert ladder.level == 1
    assert expected in reason


def test_too_many_attempts() -> None:
    ladder = Ladder()
    for name in ("a", "b", "c"):
        ladder, reason = fail(ladder, signature=name, tree=name)

    assert ladder.level == 1
    assert "3 attempts" in reason


def test_signature_ignores_timings() -> None:
    first = error_signature(["check failed"], "E assert 1\nFAILED t in 0.12s")
    again = error_signature(["check failed"], "E assert 1\nFAILED t in 3.40s")
    other = error_signature(["check failed"], "E assert 2\nFAILED t in 0.12s")

    assert first == again
    assert first != other


@pytest.mark.parametrize(("times", "repeated"), [(2, False), (3, True)])
def test_repeated_action_is_noticed(times: int, repeated: bool) -> None:
    def look() -> str:
        """Look."""
        return "seen"

    requests = [tool_request("look") for _ in range(times)]
    model = scripted_tool_model(*requests, AIMessage(content="done"))

    ran = run_tools(model, [look], system="s", prompt="p", max_calls=10)

    assert ran.repeated is repeated


class Runner:
    """ "full" needs a.txt and b.txt to say ok; other checks need one of them."""

    def __init__(self, work: Path) -> None:
        self.work = work

    def _ok(self, name: str) -> bool:
        path = self.work / name
        return path.is_file() and path.read_text(encoding="utf-8") == "ok"

    def run(self, command: str, *, network: bool = False) -> CommandResult:
        if command == "full":
            good = self._ok("a.txt") and self._ok("b.txt")
        else:
            good = self._ok("b.txt" if command == "b" else "a.txt")
        output = "" if good else f"E {command} is not ready"
        return CommandResult(
            command=command, exit_code=0 if good else 1, output=output
        )


class ScriptedBuilder:
    def __init__(self, work: Path, choose: Callable[[str], str]) -> None:
        self.work = work
        self.choose = choose  # prompt -> file to get right, or "" for junk
        self.prompts: list[str] = []

    def build(self, prompt: str, max_calls: int) -> BuildResult:
        self.prompts.append(prompt)
        name = self.choose(prompt)
        content = "ok" if name else str(len(self.prompts))
        (self.work / (name or "junk.txt")).write_text(content, encoding="utf-8")
        return BuildResult(1)


def run(
    tmp_path: Path,
    tasks: list[Task],
    builder: ScriptedBuilder,
    *planner_replies: AIMessage,
) -> RunReport:
    work = builder.work
    runner = Runner(work)
    audit = AuditLog(tmp_path / "audit.jsonl")
    model = scripted_tool_model(*planner_replies)
    return run_loop(
        tasks=tasks,
        builder=builder,
        runner=runner,
        checkpoints=Checkpoints(work, tmp_path / "points.git", audit),
        audit=audit,
        database=tmp_path / "state.sqlite",
        run_id="test",
        planner=Planner(model, FileTools(work, runner)),
    )


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "test_a.py").write_text("", encoding="utf-8")
    return folder


def levels(report: RunReport) -> list[str]:
    return re.findall(r"level (\d)", "\n".join(report.evidence))


def test_climbs_every_level_then_stops(tmp_path: Path, work: Path) -> None:
    builder = ScriptedBuilder(work, lambda prompt: "")
    task = Task(id="goal", description="do both", check="full")

    report = run(tmp_path, [task], builder, AIMessage(content="no idea"))

    assert report.status == "stopped"
    assert "all four levels" in report.reason
    assert levels(report) == ["1", "2", "3", "4"]
    assert len(builder.prompts) == 10
    assert any("Gather more evidence" in prompt for prompt in builder.prompts)
    assert not (work / "junk.txt").exists()


def test_stuck_task_is_split(tmp_path: Path, work: Path) -> None:
    def choose(prompt: str) -> str:
        if "Final step" in prompt:
            return "b.txt"
        return "a.txt" if "make a" in prompt else ""

    builder = ScriptedBuilder(work, choose)
    task = Task(id="goal", description="do both", check="full")
    split = tool_request(
        "split_task",
        step_descriptions=["make a", "make b"],
        step_test_files=["test_a.py"],
    )

    report = run(tmp_path, [task], builder, split)

    assert report.status == "done", report.reason
    assert report.done == ("goal.1", "goal")


@pytest.mark.parametrize("test_file", ["missing_test.py", "test_missing.py"])
def test_bad_split_is_refused(tmp_path: Path, work: Path, test_file: str) -> None:
    builder = ScriptedBuilder(work, lambda prompt: "")
    task = Task(id="goal", description="do both", check="full")
    split = tool_request(
        "split_task",
        step_descriptions=["make a", "make b"],
        step_test_files=[test_file],
    )

    report = run(tmp_path, [task], builder, split)

    assert report.status == "stopped"
    assert "task goal could not be split" in report.evidence


def test_replan_redoes_an_earlier_task(tmp_path: Path, work: Path) -> None:
    def choose(prompt: str) -> str:
        if prompt.startswith("Task: do a"):
            return "a.txt"
        return "b.txt" if "New plan" in prompt else ""

    builder = ScriptedBuilder(work, choose)
    tasks = [
        Task(id="a", description="do a", check="a"),
        Task(id="b", description="do b", check="b", depends_on=("a",)),
    ]
    revise = tool_request(
        "revise_plan",
        questioned_choice="how a was done",
        new_plan="another way",
        redo_task="a",
    )

    report = run(tmp_path, tasks, builder, AIMessage(content="no split"), revise)

    assert report.status == "done", report.reason
    assert "task a will be redone" in report.evidence
    assert sum(p.startswith("Task: do a") for p in builder.prompts) == 2
