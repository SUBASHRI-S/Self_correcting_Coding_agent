"""These use real Git on temporary folders."""

import subprocess
from pathlib import Path

import pytest

from app.memory.audit import AuditLog
from app.sandbox.workspace import create_workspace
from app.tools.git import Checkpoints, GitError


@pytest.fixture
def work(tmp_path: Path) -> Path:
    folder = tmp_path / "work"
    folder.mkdir()
    (folder / "code.txt").write_text("original", encoding="utf-8")
    (folder / ".gitignore").write_text("cache/\n", encoding="utf-8")
    return folder


@pytest.fixture
def audit(tmp_path: Path) -> AuditLog:
    return AuditLog(tmp_path / "audit.jsonl")


@pytest.fixture
def points(tmp_path: Path, work: Path, audit: AuditLog) -> Checkpoints:
    return Checkpoints(work, tmp_path / "checkpoints.git", audit)


def test_rollback_restores_files(points: Checkpoints, work: Path) -> None:
    start = points.start()
    (work / "code.txt").write_text("broken", encoding="utf-8")
    (work / "new").mkdir()
    (work / "new" / "file.txt").write_text("extra", encoding="utf-8")

    points.rollback(start)

    assert (work / "code.txt").read_text(encoding="utf-8") == "original"
    assert not (work / "new").exists()


def test_rollback_restores_a_deleted_file(points: Checkpoints, work: Path) -> None:
    start = points.start()
    (work / "code.txt").unlink()
    points.save("deleted the file")

    points.rollback(start)

    assert (work / "code.txt").read_text(encoding="utf-8") == "original"


def test_rollback_to_a_middle_checkpoint(points: Checkpoints, work: Path) -> None:
    points.start()
    (work / "code.txt").write_text("good step", encoding="utf-8")
    good = points.save("good step")
    (work / "code.txt").write_text("bad step", encoding="utf-8")
    points.save("bad step")

    points.rollback(good)

    assert (work / "code.txt").read_text(encoding="utf-8") == "good step"


def test_ignored_files_are_kept(points: Checkpoints, work: Path) -> None:
    (work / "cache").mkdir()
    (work / "cache" / "data").write_text("kept", encoding="utf-8")
    start = points.start()

    points.rollback(start)

    assert (work / "cache" / "data").read_text(encoding="utf-8") == "kept"


def test_changed_gitignore_cannot_hide_a_file(
    points: Checkpoints, work: Path
) -> None:
    start = points.start()
    (work / ".gitignore").write_text("cache/\nhidden.txt\n", encoding="utf-8")
    (work / "hidden.txt").write_text("extra", encoding="utf-8")

    points.rollback(start)

    assert not (work / "hidden.txt").exists()


def test_line_endings_are_kept_exactly(points: Checkpoints, work: Path) -> None:
    (work / ".gitattributes").write_text("* text eol=lf\n", encoding="utf-8")
    (work / "mixed.txt").write_bytes(b"one\r\ntwo\n")
    start = points.start()
    (work / "mixed.txt").write_bytes(b"changed")

    points.rollback(start)

    assert (work / "mixed.txt").read_bytes() == b"one\r\ntwo\n"


def test_actions_are_logged(points: Checkpoints, audit: AuditLog) -> None:
    start = points.start()
    points.rollback(start)

    assert [event.action for event in audit.read()] == ["checkpoint", "rollback"]


def test_git_folder_inside_the_copy_is_rejected(
    work: Path, audit: AuditLog
) -> None:
    with pytest.raises(GitError, match="outside"):
        Checkpoints(work, work / "checkpoints.git", audit)


@pytest.mark.parametrize("bad", ["HEAD", "--hard", "abc123", "0" * 40])
def test_unknown_checkpoint_is_rejected(
    points: Checkpoints, work: Path, bad: str
) -> None:
    points.start()
    (work / "code.txt").write_text("changed", encoding="utf-8")

    with pytest.raises(GitError):
        points.rollback(bad)

    assert (work / "code.txt").read_text(encoding="utf-8") == "changed"


def test_nested_git_folder_is_not_saved(points: Checkpoints, work: Path) -> None:
    points.start()
    (work / "inner" / ".git").mkdir(parents=True)

    with pytest.raises(GitError, match=".git folder"):
        points.save("nested")


def test_save_before_start_is_rejected(points: Checkpoints) -> None:
    with pytest.raises(GitError, match="start"):
        points.save("too early")


def _user_git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        [
            "git",
            "-c", "user.name=test",
            "-c", "user.email=test@localhost",
            "-c", "commit.gpgsign=false",
            *args,
        ],  # fmt: skip
        cwd=repo,
        capture_output=True,
        text=True,
        check=True,
    )
    return done.stdout


def test_original_branch_is_unchanged(tmp_path: Path, audit: AuditLog) -> None:
    repo = tmp_path / "project"
    repo.mkdir()
    (repo / "code.txt").write_text("original", encoding="utf-8")
    _user_git(repo, "init", "--quiet")
    _user_git(repo, "add", "--all")
    _user_git(repo, "commit", "--quiet", "--message", "first")
    # An unsaved change of the user's must survive too.
    (repo / "code.txt").write_text("not committed", encoding="utf-8")

    def snapshot() -> tuple[str, str, str]:
        return (
            _user_git(repo, "log", "--all", "--format=%H %D"),
            _user_git(repo, "status", "--porcelain"),
            (repo / "code.txt").read_text(encoding="utf-8"),
        )

    before = snapshot()
    with create_workspace(repo) as copy:
        points = Checkpoints(copy.repo, copy.repo.parent / "points.git", audit)
        start = points.start()
        (copy.repo / "code.txt").write_text("agent change", encoding="utf-8")
        points.save("agent change")
        points.rollback(start)

        restored = (copy.repo / "code.txt").read_text(encoding="utf-8")
        assert restored == "not committed"

    assert snapshot() == before
