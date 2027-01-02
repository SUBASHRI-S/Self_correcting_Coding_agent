from pathlib import Path

import pytest

from app.domain.disturbance import SuiteResults, find_disturbances, is_protected
from app.tools.test_report import read_report


def results(
    passed: str = "", failed: str = "", skipped: str = ""
) -> SuiteResults:
    return SuiteResults(
        passed=frozenset(passed.split()),
        failed=frozenset(failed.split()),
        skipped=frozenset(skipped.split()),
    )


def test_nothing_disturbed() -> None:
    found = find_disturbances(
        check_status="passed", before=results("a", "b"), after=results("a b")
    )

    assert found == []


@pytest.mark.parametrize("status", ["failed", "timed_out", "flaky"])
def test_check_that_did_not_pass(status: str) -> None:
    found = find_disturbances(check_status=status, before=None, after=None)

    assert found == [f"check {status}"]


@pytest.mark.parametrize(
    ("after", "expected"),
    [
        (results("a"), "test lost: b"),
        (results("a", skipped="b"), "test now skipped: b"),
        (results("b", "a"), "test now fails: a"),
        (None, "test report is missing"),
    ],
)
def test_test_changes(after: SuiteResults | None, expected: str) -> None:
    found = find_disturbances(
        check_status="passed", before=results("a", "b"), after=after
    )

    assert expected in found


@pytest.mark.parametrize(
    ("path", "protected"),
    [
        ("tests/test_a.py", True),
        ("Tests/test_a.py", True),
        ("pyproject.toml", True),
        ("tests/__pycache__/a.pyc", False),
        ("src/a.py", False),
    ],
)
def test_protected_paths(path: str, protected: bool) -> None:
    assert is_protected(path, ["tests/", "pyproject.toml"]) is protected


def test_report_is_read(tmp_path: Path) -> None:
    (tmp_path / "report.xml").write_text(
        '<testsuite><testcase classname="t" name="ok"/>'
        '<testcase classname="t" name="bad"><failure/></testcase>'
        '<testcase classname="t" name="later"><skipped/></testcase>'
        '<testcase classname="" name="broken_file"><error/></testcase>'
        "</testsuite>",
        encoding="utf-8",
    )

    found = read_report(tmp_path, "report.xml")

    assert found == results("t::ok", "t::bad", "t::later")


@pytest.mark.parametrize("text", ["not xml", "<!DOCTYPE x><testsuite/>"])
def test_unusable_report(tmp_path: Path, text: str) -> None:
    (tmp_path / "report.xml").write_text(text, encoding="utf-8")

    assert read_report(tmp_path, "report.xml") is None


def test_report_outside_the_project_is_ignored(tmp_path: Path) -> None:
    (tmp_path / "report.xml").write_text("<testsuite/>", encoding="utf-8")
    work = tmp_path / "work"
    work.mkdir()

    assert read_report(work, "../report.xml") is None
