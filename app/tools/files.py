"""The Builder's tools. Files stay inside the copy; commands stay in the sandbox."""

from collections.abc import Iterator
from pathlib import Path

from app.tools.checks import Runner

HIDDEN_FOLDERS = {".git", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
MAX_TEXT = 6_000  # characters returned to the model at once
MAX_FILE_BYTES = 1_000_000
MAX_LISTED = 200
MAX_MATCHES = 50


class FileTools:
    def __init__(self, work_tree: Path, runner: Runner) -> None:
        self.root = work_tree.resolve()
        self.runner = runner

    def _path(self, name: str) -> Path:
        path = (self.root / name).resolve()
        if path == self.root or not path.is_relative_to(self.root):
            raise ValueError(f"path is outside the project: {name}")
        if ".git" in (part.lower() for part in path.relative_to(self.root).parts):
            raise ValueError("Git files cannot be used")
        return path

    def _files(self) -> Iterator[Path]:
        for path in sorted(self.root.rglob("*")):
            parts = path.relative_to(self.root).parts
            if HIDDEN_FOLDERS.intersection(parts) or path.is_symlink():
                continue
            if path.is_file():
                yield path

    def _read(self, path: Path) -> str:
        if path.stat().st_size > MAX_FILE_BYTES:
            raise ValueError("file is too large")
        with path.open(encoding="utf-8", newline="") as file:
            return file.read()

    def _write(self, path: Path, content: str) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8", newline="")

    def list_files(self) -> str:
        """List the files in the project."""
        names = [path.relative_to(self.root).as_posix() for path in self._files()]
        shown = "\n".join(names[:MAX_LISTED])
        return shown + ("\n[more files not shown]" if len(names) > MAX_LISTED else "")

    def read_file(self, path: str, start_line: int = 1) -> str:
        """Read a text file, starting at the given line number."""
        lines = self._read(self._path(path)).splitlines()
        text = "\n".join(lines[max(start_line, 1) - 1 :])
        if len(text) > MAX_TEXT:
            return text[:MAX_TEXT] + "\n[cut: call again with a later start_line]"
        return text

    def search(self, text: str) -> str:
        """Find lines that contain the text, in all project files."""
        matches: list[str] = []
        for path in self._files():
            try:
                content = self._read(path)
            except (OSError, ValueError):
                continue  # unreadable, binary or very large
            name = path.relative_to(self.root).as_posix()
            for number, line in enumerate(content.splitlines(), start=1):
                if text in line:
                    matches.append(f"{name}:{number}: {line[:200]}")
                if len(matches) >= MAX_MATCHES:
                    return "\n".join(matches)
        return "\n".join(matches) or "no matches"

    def replace_text(self, path: str, old: str, new: str) -> str:
        """Replace one exact piece of text in a file. It must occur only once."""
        target = self._path(path)
        content = self._read(target)
        if old not in content and "\r\n" in content:
            old = old.replace("\r\n", "\n").replace("\n", "\r\n")
            new = new.replace("\r\n", "\n").replace("\n", "\r\n")
        count = content.count(old) if old else 0
        if count != 1:
            return f"error: the old text occurs {count} times; it must occur once"
        self._write(target, content.replace(old, new))
        return "replaced"

    def write_file(self, path: str, content: str) -> str:
        """Create a file, or replace all of its content."""
        self._write(self._path(path), content)
        return "written"

    def run_command(self, command: str) -> str:
        """Run a shell command in the sandbox, in the project folder. No network."""
        result = self.runner.run(command)
        state = "timed out" if result.timed_out else f"exit code {result.exit_code}"
        return f"{state}\n{result.output[-MAX_TEXT:]}"
