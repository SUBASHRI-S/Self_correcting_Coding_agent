from collections.abc import Callable
from pathlib import Path

import pytest

from app.memory.audit import AuditError, AuditLog


@pytest.fixture
def log(tmp_path: Path) -> AuditLog:
    audit = AuditLog(tmp_path / "runs" / "abc" / "audit.jsonl")
    for number in ("one", "two", "three"):
        audit.record("tester", "step", number)
    return audit


def test_new_log_is_empty(tmp_path: Path) -> None:
    assert AuditLog(tmp_path / "audit.jsonl").read() == []


def test_entries_are_chained(log: AuditLog) -> None:
    first, second, third = log.read()

    assert [first.detail, second.detail, third.detail] == ["one", "two", "three"]
    assert second.previous_hash == first.hash
    assert third.previous_hash == second.hash


@pytest.mark.parametrize(
    "change",
    [
        lambda lines: [lines[0].replace('"one"', '"ONE"'), *lines[1:]],
        lambda lines: [lines[0], lines[2]],
        lambda lines: [lines[1], lines[0], lines[2]],
        lambda lines: [lines[0], "not an entry", lines[2]],
    ],
    ids=["edited", "removed", "reordered", "damaged"],
)
def test_changed_log_is_detected(
    log: AuditLog, change: Callable[[list[str]], list[str]]
) -> None:
    lines = log.path.read_text(encoding="utf-8").splitlines()
    log.path.write_text("\n".join(change(lines)) + "\n", encoding="utf-8")

    with pytest.raises(AuditError):
        log.read()
    with pytest.raises(AuditError):
        log.record("tester", "step", "four")


def test_partial_entry_is_detected(log: AuditLog) -> None:
    log.path.write_bytes(log.path.read_bytes()[:-1])

    with pytest.raises(AuditError):
        log.read()


def test_unusual_characters_survive(tmp_path: Path) -> None:
    audit = AuditLog(tmp_path / "audit.jsonl")
    detail = "line\none\u2028two é"

    audit.record("tester", "step", detail)

    assert audit.read()[0].detail == detail
