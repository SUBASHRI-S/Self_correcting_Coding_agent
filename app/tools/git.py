"""Checkpoints of the temporary copy, kept in a Git folder outside that copy.

This never touches the user's repository. Project code runs in the copy, so the
Git history and settings live where that code cannot change them.
"""

import hashlib
import os
import re
import subprocess
from pathlib import Path

from app.memory.audit import AuditLog

GIT_TIMEOUT_SECONDS = 300
ACTOR = "checkpoints"
# Save files byte for byte, whatever the project's .gitattributes says.
ATTRIBUTES = "* -text -filter -ident -working-tree-encoding\n"


class GitError(Exception):
    """A checkpoint could not be saved or restored."""


class Checkpoints:
    def __init__(self, work_tree: Path, git_dir: Path, audit: AuditLog) -> None:
        self.work_tree = work_tree.resolve()
        self.git_dir = git_dir.resolve()
        self.audit = audit
        self.first: str | None = None
        if self.git_dir.is_relative_to(self.work_tree):
            raise GitError("The Git folder must be outside the copied project")
        # An empty file that stands in for the user's own Git settings.
        self._empty = self.git_dir.with_name(self.git_dir.name + ".empty")

    def _git(self, *args: str) -> str:
        env = {
            name: value
            for name, value in os.environ.items()
            if not name.upper().startswith("GIT_")
        }
        env["GIT_CONFIG_GLOBAL"] = str(self._empty)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        command = [
            "git",
            f"--git-dir={self.git_dir}",
            f"--work-tree={self.work_tree}",
        ]
        for setting in (
            "user.name=agents",
            "user.email=agents@localhost",
            "commit.gpgsign=false",
            "core.autocrlf=false",
            "core.longpaths=true",
            "core.fsmonitor=false",
            f"core.hooksPath={self._empty}",
            f"core.excludesFile={self._empty}",
            f"core.attributesFile={self._empty}",
        ):
            command += ["-c", setting]
        try:
            done = subprocess.run(
                [*command, *args],
                cwd=self.work_tree,
                env=env,
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                timeout=GIT_TIMEOUT_SECONDS,
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            raise GitError(f"Git did not respond: {error}") from error
        if done.returncode != 0:
            raise GitError(f"git {args[0]} failed: {done.stderr.strip()}")
        return done.stdout.strip()

    def _commit(self, message: str) -> str:
        # Git would save a nested repository as a pointer and lose its files.
        if next(self.work_tree.rglob(".git"), None) is not None:
            raise GitError("The copy contains a .git folder, so it cannot be saved")
        self._git("add", "--all")
        self._git("commit", "--allow-empty", "--no-verify", "--message", message)
        checkpoint = self._git("rev-parse", "HEAD")
        self.audit.record(ACTOR, "checkpoint", f"{checkpoint} {message}")
        return checkpoint

    def start(self, message: str = "start") -> str:
        """Create the checkpoint store and save the copy as it is now."""
        if self.git_dir.exists():
            raise GitError(f"Checkpoint store already exists: {self.git_dir}")
        self._empty.parent.mkdir(parents=True, exist_ok=True)
        self._empty.write_text("", encoding="utf-8")
        self._git("init", "--quiet", "--template=")
        info = self.git_dir / "info"
        info.mkdir(exist_ok=True)
        (info / "attributes").write_text(ATTRIBUTES, encoding="utf-8")
        self.first = self._commit(message)
        return self.first

    def save(self, message: str) -> str:
        """Save the copy and return the checkpoint ID."""
        if not self.git_dir.is_dir():
            raise GitError("Call start() before save()")
        return self._commit(message)

    def changed_files(self) -> list[str]:
        """Files added, changed or removed since the last checkpoint."""
        self._git("add", "--all")
        output = self._git("diff", "--cached", "--name-only", "--no-renames", "-z")
        return [name for name in output.split("\0") if name]

    def save_patch(self, path: Path) -> None:
        """Write everything changed since start() as a patch for "git apply"."""
        if self.first is None:
            raise GitError("Call start() before save_patch()")
        self._git(
            "diff",
            "--binary",
            "--no-renames",
            f"--output={path.resolve()}",
            self.first,
            "HEAD",
            "--",
            ".",
            ":(exclude,glob)**/__pycache__/**",
            ":(exclude,glob)**/.pytest_cache/**",
            ":(exclude,glob)**/.agents-report.xml",
        )

    def fingerprint(self) -> str:
        """The same file contents give the same value. Caches do not count."""
        self._git("add", "--all")
        entries = [
            entry
            for entry in self._git("ls-files", "--stage", "-z").split("\0")
            if entry
            and not {"__pycache__", ".pytest_cache", ".agents-report.xml"}
            & set(entry.split("\t", 1)[-1].split("/"))
        ]
        return hashlib.sha256("\0".join(entries).encode("utf-8")).hexdigest()

    def rollback(self, checkpoint: str) -> None:
        """Make the copy match a checkpoint.

        Files that the project's .gitignore hides are left as they are.
        """
        if not re.fullmatch(r"[0-9a-f]{40}", checkpoint):
            raise GitError(f"Not a checkpoint ID: {checkpoint}")
        self._git("reset", "--hard", "--quiet", checkpoint)
        # Runs after the reset, so the checkpoint's own .gitignore applies.
        self._git("clean", "-ffd", "--quiet")
        self.audit.record(ACTOR, "rollback", checkpoint)
