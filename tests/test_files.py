from pathlib import Path

import pytest

from app.domain.checks import CommandResult
from app.tools.files import FileTools


class EchoRunner:
    def run(self, command: str, *, network: bool = False) -> CommandResult:
        assert network is False
        return CommandResult(command=command, exit_code=0, output=command)


@pytest.fixture
def tools(tmp_path: Path) -> FileTools:
    work = tmp_path / "work"
    (work / "__pycache__").mkdir(parents=True)
    (work / "__pycache__" / "x.pyc").write_bytes(b"\x00")
    (work / "code.py").write_bytes(b"one\r\ntwo\r\n")
    return FileTools(work, EchoRunner())


def test_list_leaves_out_caches(tools: FileTools) -> None:
    assert tools.list_files() == "code.py"


def test_read_and_search(tools: FileTools) -> None:
    assert tools.read_file("code.py", start_line=2) == "two"
    assert tools.search("tw") == "code.py:2: two"
    assert tools.search("missing") == "no matches"


def test_replace_keeps_windows_line_endings(tools: FileTools) -> None:
    assert tools.replace_text("code.py", "one\ntwo", "1\n2") == "replaced"

    assert (tools.root / "code.py").read_bytes() == b"1\r\n2\r\n"


@pytest.mark.parametrize("old", ["missing", "o", ""])
def test_replace_needs_exactly_one_match(tools: FileTools, old: str) -> None:
    assert tools.replace_text("code.py", old, "x").startswith("error")
    assert (tools.root / "code.py").read_bytes() == b"one\r\ntwo\r\n"


def test_write_creates_folders(tools: FileTools) -> None:
    assert tools.write_file("new/file.txt", "hello") == "written"

    assert tools.read_file("new/file.txt") == "hello"


@pytest.mark.parametrize("name", ["../outside.txt", ".git/config", "."])
def test_unsafe_paths_are_rejected(tools: FileTools, name: str) -> None:
    with pytest.raises(ValueError):
        tools.write_file(name, "x")

    assert not (tools.root.parent / "outside.txt").exists()


def test_command_goes_to_the_sandbox(tools: FileTools) -> None:
    assert tools.run_command("pytest -q") == "exit code 0\npytest -q"
