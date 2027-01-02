"""The loop with a scripted model, real Git and a pretend check runner."""

from collections.abc import Sequence
from pathlib import Path

import pytest

from app.agents.fake import edit_reply, scripted_model
from app.domain.checks import CommandResult
from app.domain.run import RunLimits, RunReport, Task
from app.graph.loop import run_loop
from app.memory.audit import AuditLog
from app.tools.git import Checkpoints


class FileRunner:
    """The check "x.txt" passes when that file says "ok".

    The check "suite" reads lines like "name pass" from suite.txt, writes a
    test report and passes when no line says "fail".
    """

    def __init__(self, work: Path) -> None:
        self.work = work

    def run(self, command: str, *, network: bool = False) -> CommandResult:
        name = "suite.txt" if command == "suite" else command
        path = self.work / name
        text = path.read_text(encoding="utf-8") if path.is_file() else ""
        if command == "suite":
            cases = ""
            for line in text.splitlines():
                test, outcome = line.split()
                inner = {"pass": "", "fail": "<failure/>", "skip": "<skipped/>"}
                cases += f'<testcase classname="t" name="{test}">'
                cases += f"{inner[outcome]}</testcase>"
            report = f"<testsuite>{cases}</testsuite>"
            (self.work / "report.xml").write_text(report, encoding="utf-8")
            passed = "fail" not in text
        else:
            passed = text == "ok"
        return CommandResult(command=command, exit_code=0 if passed else 1, output="")


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "suite.txt").write_text("one fail\ntwo pass\n", encoding="utf-8")
    return folder


def task(name: str, *depends_on: str, check: str = "") -> Task:
    return Task(
        id=name,
        description=f"do {name}",
        check=check or f"{name}.txt",
        depends_on=depends_on,
    )


def run(
    tmp_path: Path,
    work: Path,
    tasks: Sequence[Task],
    *replies: str,
    limits: RunLimits | None = None,
    protected: Sequence[str] = (),
) -> RunReport:
    audit = AuditLog(tmp_path / "audit.jsonl")
    return run_loop(
        tasks=tasks,
        model=scripted_model(*replies),
        runner=FileRunner(work),
        checkpoints=Checkpoints(work, tmp_path / "points.git", audit),
        audit=audit,
        database=tmp_path / "state.sqlite",
        run_id="test",
        limits=limits,
        report_path="report.xml",
        protected=protected,
    )


def read(work: Path, name: str) -> str:
    return (work / name).read_text(encoding="utf-8")


def test_all_tasks_done(tmp_path: Path, work: Path) -> None:
    report = run(
        tmp_path,
        work,
        [task("a"), task("b", "a")],
        edit_reply({"a.txt": "ok"}),
        edit_reply({"b.txt": "ok"}),
    )

    assert report.status == "done"
    assert report.done == ("a", "b")
    assert report.model_calls == 2
    assert (tmp_path / "state.sqlite").is_file()


def test_failed_check_is_rolled_back_and_retried(
    tmp_path: Path, work: Path
) -> None:
    report = run(
        tmp_path,
        work,
        [task("a")],
        edit_reply({"a.txt": "wrong", "junk.txt": "x"}),
        edit_reply({"a.txt": "ok"}),
    )

    assert report.status == "done"
    assert not (work / "junk.txt").exists()
    assert "check failed" in report.evidence[0]


def test_protected_file_change_is_rejected(tmp_path: Path, work: Path) -> None:
    report = run(
        tmp_path,
        work,
        [task("a")],
        edit_reply({"a.txt": "ok", "tests/test_a.py": "cheat"}),
        edit_reply({"a.txt": "ok"}),
        protected=["tests/"],
    )

    assert report.status == "done"
    assert not (work / "tests").exists()
    assert "protected file changed" in report.evidence[0]


@pytest.mark.parametrize(
    ("cheat", "expected"),
    [
        ("two pass\n", "test lost: t::one"),
        ("one skip\ntwo pass\n", "test now skipped: t::one"),
    ],
)
def test_removing_or_skipping_a_test_is_rejected(
    tmp_path: Path, work: Path, cheat: str, expected: str
) -> None:
    report = run(
        tmp_path,
        work,
        [task("fix", check="suite")],
        edit_reply({"suite.txt": cheat}),
        edit_reply({"suite.txt": "one pass\ntwo pass\n"}),
    )

    assert report.status == "done"
    assert expected in report.evidence[0]


def test_regression_is_found_and_dependants_redone(
    tmp_path: Path, work: Path
) -> None:
    report = run(
        tmp_path,
        work,
        [task("a"), task("b", "a"), task("c", "b")],
        edit_reply({"a.txt": "ok"}),
        edit_reply({"b.txt": "ok", "a.txt": "broken"}),
        edit_reply({"c.txt": "ok"}),
        edit_reply({"b.txt": "ok"}),
        edit_reply({"c.txt": "ok"}),
    )

    assert report.status == "done"
    assert report.model_calls == 5
    assert read(work, "a.txt") == "ok"
    assert any("task b broke a.txt" in line for line in report.evidence)


def test_attempt_limit_gives_a_report(tmp_path: Path, work: Path) -> None:
    report = run(
        tmp_path,
        work,
        [task("a"), task("b", "a")],
        edit_reply({"a.txt": "ok"}),
        edit_reply({"b.txt": "never"}),
        limits=RunLimits(max_attempts_per_task=2),
    )

    assert report.status == "stopped"
    assert report.reason == "attempt limit reached on task b"
    assert report.done == ("a",)
    assert report.not_done == ("b",)
    assert len(report.evidence) == 2
    assert report.next_options
    assert read(work, "a.txt") == "ok"
    assert not (work / "b.txt").exists()


def test_model_call_limit(tmp_path: Path, work: Path) -> None:
    report = run(
        tmp_path,
        work,
        [task("a")],
        edit_reply({"a.txt": "wrong"}),
        limits=RunLimits(max_model_calls=1),
    )

    assert report.status == "stopped"
    assert report.reason == "model call limit reached"
    assert report.model_calls == 1


@pytest.mark.parametrize(
    "reply",
    [
        "not json",
        edit_reply({"../outside.txt": "x"}),
        edit_reply({".git/config": "x"}),
    ],
)
def test_unusable_reply_changes_nothing(
    tmp_path: Path, work: Path, reply: str
) -> None:
    report = run(
        tmp_path,
        work,
        [task("a")],
        reply,
        limits=RunLimits(max_attempts_per_task=1),
    )

    assert report.status == "stopped"
    assert not (tmp_path / "outside.txt").exists()
    assert not (work / ".git").exists()


def test_circular_tasks_are_rejected(tmp_path: Path, work: Path) -> None:
    with pytest.raises(ValueError, match="circle"):
        run(tmp_path, work, [task("a", "b"), task("b", "a")])
