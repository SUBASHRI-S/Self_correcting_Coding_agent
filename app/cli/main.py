"""The `agents` command. Most commands are placeholders until later tasks."""

import uuid
from datetime import datetime
from pathlib import Path
from typing import Annotated, NoReturn

import typer

from app.agents.builder import ToolBuilder
from app.agents.models import ModelError, create_model
from app.core.config import (
    DEFAULT_CONFIG_PATH,
    ConfigError,
    Settings,
    load_settings,
)
from app.domain.checks import Profile
from app.domain.run import RunLimits, RunReport, Task
from app.graph.loop import run_loop
from app.memory.audit import AuditError, AuditLog
from app.sandbox.docker import DockerSandbox, Limits, SandboxError
from app.sandbox.workspace import create_workspace
from app.tools.checks import SetupError, run_setup
from app.tools.files import FileTools
from app.tools.git import Checkpoints, GitError

# Exit codes (see INTERFACE.md).
EXIT_NEEDS_HELP = 1
EXIT_SETUP_PROBLEM = 2

DEFAULT_IMAGE = "python:3.13-slim"
DEFAULT_SETUP = "pip install --user pytest"
REPORT_PATH = ".agents-report.xml"
# Makes pytest write a report, so lost or skipped tests are noticed.
REPORT_PREFIX = f'export PYTEST_ADDOPTS="--junitxml=/workspace/{REPORT_PATH}"; '
PROTECTED = (
    "tests/",
    "*/tests/*",
    "test_*.py",
    "*/test_*.py",
    "*_test.py",
    "conftest.py",
    "*/conftest.py",
    "pyproject.toml",
    "pytest.ini",
    "tox.ini",
    "setup.cfg",
)

app = typer.Typer(
    help="Agents that change code, check it, roll back and try again.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode=None,
    pretty_exceptions_show_locals=False,
)
lessons_app = typer.Typer(
    help="Work with saved lessons.",
    no_args_is_help=True,
    rich_markup_mode=None,
)
app.add_typer(lessons_app, name="lessons")

RunId = Annotated[str, typer.Argument(help="ID of the run.")]


def _not_built(command: str) -> NoReturn:
    typer.echo(f"'{command}' is not built yet.", err=True)
    raise typer.Exit(EXIT_SETUP_PROBLEM)


def _execute(
    repo: Path, goal: str, checks: list[str], settings: Settings,
    image: str, setup: list[str],
) -> tuple[RunReport, Path]:  # fmt: skip
    """Run the loop on a copy of the project and save the changes as a patch."""
    model = create_model(settings)
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}-{uuid.uuid4().hex[:6]}"
    run_dir = (Path.cwd() / "runs" / run_id).resolve()
    limits = Limits(
        timeout_seconds=settings.command_timeout_seconds,
        memory_mb=settings.memory_limit_mb,
        cpus=settings.cpu_limit,
    )
    profile = Profile(image=image, setup=tuple(setup), checks=tuple(checks))
    task = Task(
        id="goal",
        description=goal,
        check=REPORT_PREFIX + " && ".join(profile.checks),
    )

    with create_workspace(repo) as workspace:
        run_dir.mkdir(parents=True)
        sandbox = DockerSandbox(workspace, profile.image, limits)
        typer.echo("Setting up the sandbox...")
        run_setup(sandbox, profile)
        audit = AuditLog(run_dir / "audit.jsonl")
        checkpoints = Checkpoints(
            workspace.repo, workspace.repo.parent / "checkpoints.git", audit
        )
        builder = ToolBuilder(
            model, FileTools(workspace.repo, sandbox), on_step=typer.echo
        )
        typer.echo("Working. A local model can take several minutes.")
        report = run_loop(
            tasks=[task],
            builder=builder,
            runner=sandbox,
            checkpoints=checkpoints,
            audit=audit,
            database=run_dir / "state.sqlite",
            run_id=run_id,
            limits=RunLimits(
                max_attempts_per_task=settings.max_attempts_per_level,
                max_model_calls=settings.max_model_calls_per_run,
            ),
            report_path=REPORT_PATH,
            protected=PROTECTED,
        )
        patch = run_dir / "changes.patch"
        checkpoints.save_patch(patch)
    return report, patch


@app.command()
def run(
    repo: Annotated[str, typer.Argument(help="Path to the project folder.")],
    goal: Annotated[str, typer.Option(help="Goal in plain English.")],
    check: Annotated[
        list[str] | None,
        typer.Option(help="Command that exits 0 on success. Can be repeated."),
    ] = None,
    config: Annotated[
        Path, typer.Option(help="Settings file.")
    ] = DEFAULT_CONFIG_PATH,
    image: Annotated[str, typer.Option(help="Container image.")] = DEFAULT_IMAGE,
    setup: Annotated[
        list[str] | None,
        typer.Option(help="Setup command with network access. Can be repeated."),
    ] = None,
) -> None:
    """Start a run that works towards a goal."""
    try:
        settings = load_settings(config)
        if not check:
            typer.echo("Give at least one --check command.", err=True)
            raise typer.Exit(EXIT_SETUP_PROBLEM)
        report, patch = _execute(
            Path(repo), goal, check, settings, image, setup or [DEFAULT_SETUP]
        )
    except (
        ConfigError, ModelError, SandboxError, SetupError, GitError, AuditError,
        OSError,
    ) as error:  # fmt: skip
        typer.echo(str(error), err=True)
        raise typer.Exit(EXIT_SETUP_PROBLEM) from error

    typer.echo(f"\nResult: {report.status} ({report.reason})")
    typer.echo(f"Model calls: {report.model_calls}")
    for line in report.evidence:
        typer.echo(f"- {line}")
    typer.echo(f"Changes: {patch}")
    typer.echo("Your project folder was not changed.")
    if report.status != "done":
        for option in report.next_options:
            typer.echo(f"Next: {option}")
        raise typer.Exit(EXIT_NEEDS_HELP)


@app.command()
def resume(run_id: RunId) -> None:
    """Continue a stopped run."""
    _not_built("resume")


@app.command()
def report(run_id: RunId) -> None:
    """Show the report for a run."""
    _not_built("report")


@app.command()
def publish(run_id: RunId) -> None:
    """Publish a run after your approval."""
    _not_built("publish")


@lessons_app.command("list")
def list_lessons() -> None:
    """List saved lessons."""
    _not_built("lessons list")
