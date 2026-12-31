import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from app.cli.main import app

runner = CliRunner()


@pytest.mark.parametrize("name", ["run", "resume", "report", "lessons", "publish"])
def test_help_lists_command(name: str) -> None:
    result = runner.invoke(app, ["--help"])

    assert result.exit_code == 0
    assert re.search(rf"^\s+{name}\b", result.output, re.MULTILINE)


def test_lessons_help_lists_list() -> None:
    result = runner.invoke(app, ["lessons", "--help"])

    assert result.exit_code == 0
    assert re.search(r"^\s+list\b", result.output, re.MULTILINE)


@pytest.mark.parametrize(
    "args",
    [
        ["run", ".", "--goal", "fix it"],
        ["resume", "abc"],
        ["report", "abc"],
        ["publish", "abc"],
        ["lessons", "list"],
    ],
)
def test_unbuilt_command_does_not_report_success(args: list[str]) -> None:
    result = runner.invoke(app, args)

    assert result.exit_code == 2
    assert "not built yet" in result.output


def test_run_rejects_missing_settings_file(tmp_path: Path) -> None:
    missing = tmp_path / "missing.yaml"

    result = runner.invoke(
        app, ["run", ".", "--goal", "fix it", "--config", str(missing)]
    )

    assert result.exit_code == 2
    assert "Cannot read settings file" in result.output
