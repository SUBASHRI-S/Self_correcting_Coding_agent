"""Make a temporary copy of a repository for the sandbox to work on."""

import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

SKIPPED_NAMES = {".git", ".venv", "__pycache__", ".env", ".envrc"}


@dataclass(frozen=True)
class Workspace:
    repo: Path  # the copy of the repository
    home: Path  # where setup steps install things; kept outside the copy


def _is_link(path: Path) -> bool:
    return path.is_symlink() or path.is_junction()


def _is_secret_or_skipped(name: str) -> bool:
    lower = name.lower()
    if lower == ".env.example":
        return False
    if lower in SKIPPED_NAMES or lower.startswith(".env."):
        return True
    return lower.endswith(".env")


def _ignore(directory: str, names: list[str]) -> set[str]:
    # Links are skipped because they can point at files outside the repository.
    return {
        name
        for name in names
        if _is_secret_or_skipped(name) or _is_link(Path(directory) / name)
    }


@contextmanager
def create_workspace(source: Path) -> Iterator[Workspace]:
    """Copy source into a temporary folder and delete the copy afterwards."""
    if not source.is_dir():
        raise NotADirectoryError(f"Repository folder not found: {source}")

    with tempfile.TemporaryDirectory(
        prefix="agents-", ignore_cleanup_errors=True
    ) as temporary:
        root = Path(temporary).resolve()
        repo = root / "repo"
        home = root / "home"
        shutil.copytree(source, repo, ignore=_ignore)
        home.mkdir()
        yield Workspace(repo=repo, home=home)
