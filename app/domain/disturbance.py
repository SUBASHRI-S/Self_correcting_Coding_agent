"""Decide whether a change broke something. Fixed rules, never a model."""

from collections.abc import Sequence
from fnmatch import fnmatchcase

from pydantic import BaseModel, ConfigDict

CACHE_FOLDERS = {"__pycache__", ".pytest_cache"}


class SuiteResults(BaseModel):
    """Test names from one run of a check, grouped by outcome."""

    model_config = ConfigDict(frozen=True)

    passed: frozenset[str] = frozenset()
    failed: frozenset[str] = frozenset()
    skipped: frozenset[str] = frozenset()


def is_protected(path: str, patterns: Sequence[str]) -> bool:
    """A pattern ending in "/" protects a whole folder. Case is ignored."""
    lower = path.lower()
    if CACHE_FOLDERS.intersection(lower.split("/")):
        return False
    for pattern in patterns:
        wanted = pattern.lower()
        if wanted.endswith("/"):
            if lower.startswith(wanted):
                return True
        elif fnmatchcase(lower, wanted):
            return True
    return False


def find_disturbances(
    *,
    check_status: str,
    before: SuiteResults | None,
    after: SuiteResults | None,
    changed_files: Sequence[str] = (),
    protected: Sequence[str] = (),
) -> list[str]:
    """Return every problem found. An empty list means nothing was disturbed."""
    problems: list[str] = []
    if check_status != "passed":
        problems.append(f"check {check_status}")
    problems += [
        f"protected file changed: {path}"
        for path in changed_files
        if is_protected(path, protected)
    ]
    if before is None:
        return problems
    if after is None:
        return [*problems, "test report is missing"]

    known = before.passed | before.failed | before.skipped
    present = after.passed | after.failed | after.skipped
    problems += [f"test lost: {name}" for name in sorted(known - present)]
    newly_skipped = (after.skipped - before.skipped) & known
    problems += [f"test now skipped: {name}" for name in sorted(newly_skipped)]
    broken = after.failed & before.passed
    problems += [f"test now fails: {name}" for name in sorted(broken)]
    return problems
