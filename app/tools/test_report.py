"""Read a JUnit XML test report written by a check. The file is untrusted."""

from pathlib import Path
from xml.etree import ElementTree

from app.domain.disturbance import SuiteResults

MAX_REPORT_BYTES = 5_000_000


def _inside(work_tree: Path, report_path: str) -> Path | None:
    root = work_tree.resolve()
    path = (root / report_path).resolve()
    return path if path.is_relative_to(root) and path != root else None


def remove_report(work_tree: Path, report_path: str) -> None:
    """Delete an old report so it can never be mistaken for a new one."""
    path = _inside(work_tree, report_path)
    if path is not None and path.is_file():
        path.unlink()


def read_report(work_tree: Path, report_path: str) -> SuiteResults | None:
    """Return the results, or None if there is no usable report."""
    path = _inside(work_tree, report_path)
    if path is None or not path.is_file() or path.stat().st_size > MAX_REPORT_BYTES:
        return None
    data = path.read_bytes()
    if b"<!DOCTYPE" in data:
        return None
    try:
        root = ElementTree.fromstring(data)
    except ElementTree.ParseError:
        return None

    passed: set[str] = set()
    failed: set[str] = set()
    skipped: set[str] = set()
    for case in root.iter("testcase"):
        classname = case.get("classname", "")
        # A file that cannot be imported is reported as an error, not as a test.
        if case.find("error") is not None and not classname:
            continue
        name = f"{classname}::{case.get('name', '')}"
        if case.find("failure") is not None or case.find("error") is not None:
            failed.add(name)
        elif case.find("skipped") is not None:
            skipped.add(name)
        else:
            passed.add(name)
    return SuiteResults(
        passed=frozenset(passed),
        failed=frozenset(failed),
        skipped=frozenset(skipped),
    )
