from pathlib import Path

import pytest

from app.sandbox import workspace
from app.sandbox.workspace import create_workspace


def make_repo(root: Path) -> Path:
    repo = root / "project"
    (repo / ".git").mkdir(parents=True)
    (repo / "src").mkdir()
    (repo / "src" / "code.py").write_text("original", encoding="utf-8")
    (repo / "src" / ".env").write_text("SECRET=1", encoding="utf-8")
    (repo / ".env.local").write_text("SECRET=2", encoding="utf-8")
    (repo / ".envrc").write_text("SECRET=3", encoding="utf-8")
    (repo / "prod.env").write_text("SECRET=4", encoding="utf-8")
    (repo / ".env.example").write_text("SECRET=", encoding="utf-8")
    return repo


def test_copy_leaves_out_secrets_and_git(tmp_path: Path) -> None:
    with create_workspace(make_repo(tmp_path)) as copy:
        assert (copy.repo / "src" / "code.py").is_file()
        assert (copy.repo / ".env.example").is_file()
        assert not (copy.repo / "src" / ".env").exists()
        assert not (copy.repo / ".env.local").exists()
        assert not (copy.repo / ".envrc").exists()
        assert not (copy.repo / "prod.env").exists()
        assert not (copy.repo / ".git").exists()


def test_original_is_unchanged_and_copy_is_removed(tmp_path: Path) -> None:
    repo = make_repo(tmp_path)

    with create_workspace(repo) as copy:
        (copy.repo / "src" / "code.py").write_text("changed", encoding="utf-8")
        copied = copy.repo

    assert (repo / "src" / "code.py").read_text(encoding="utf-8") == "original"
    assert not copied.exists()


def test_links_are_not_copied(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo = make_repo(tmp_path)
    (repo / "link.txt").write_text("outside", encoding="utf-8")
    # Creating real links needs extra rights on Windows, so pretend this is one.
    monkeypatch.setattr(workspace, "_is_link", lambda path: path.name == "link.txt")

    with create_workspace(repo) as copy:
        assert not (copy.repo / "link.txt").exists()


def test_missing_repository_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(NotADirectoryError):
        with create_workspace(tmp_path / "missing"):
            pass
