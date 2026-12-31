"""The `agents` command. Most commands are placeholders until later tasks."""

from pathlib import Path
from typing import Annotated, NoReturn

import typer

from app.core.config import DEFAULT_CONFIG_PATH, ConfigError, load_settings

# Exit code for "baseline or setup problem" (see INTERFACE.md).
EXIT_SETUP_PROBLEM = 2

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


@app.command()
def run(
    repo: Annotated[str, typer.Argument(help="Path to the Git repository.")],
    goal: Annotated[str, typer.Option(help="Goal in plain English.")],
    check: Annotated[
        list[str] | None,
        typer.Option(help="Command that exits 0 on success. Can be repeated."),
    ] = None,
    config: Annotated[
        Path, typer.Option(help="Settings file.")
    ] = DEFAULT_CONFIG_PATH,
) -> None:
    """Start a run that works towards a goal."""
    try:
        load_settings(config)
    except ConfigError as error:
        typer.echo(str(error), err=True)
        raise typer.Exit(EXIT_SETUP_PROBLEM) from error
    _not_built("run")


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
