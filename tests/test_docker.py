"""These use real Docker. If Docker is not running they fail, never skip."""

import subprocess
from collections.abc import Iterator
from pathlib import Path

import pytest

from app.domain.checks import CheckStatus, Profile
from app.sandbox.docker import NAME_PREFIX, DockerSandbox, Limits, SandboxError
from app.sandbox.workspace import Workspace, create_workspace
from app.tools.checks import run_checks

pytestmark = pytest.mark.docker

IMAGE = "python:3.13-slim"


@pytest.fixture
def copy(tmp_path: Path) -> Iterator[Workspace]:
    (tmp_path / "code.txt").write_text("original", encoding="utf-8")
    with create_workspace(tmp_path) as workspace:
        yield workspace


@pytest.fixture
def sandbox(copy: Workspace) -> DockerSandbox:
    return DockerSandbox(copy, IMAGE, Limits(timeout_seconds=60))


def test_pass_and_fail_are_detected(sandbox: DockerSandbox) -> None:
    good = sandbox.run("echo hello")
    bad = sandbox.run("echo broken >&2; exit 3")

    assert good.passed
    assert "hello" in good.output
    assert bad.exit_code == 3
    assert not bad.passed
    assert "broken" in bad.output


def test_flaky_check_is_reported(sandbox: DockerSandbox) -> None:
    command = 'test -f "$HOME/seen" || { touch "$HOME/seen"; exit 1; }'

    results = run_checks(sandbox, Profile(image=IMAGE, checks=(command,)))

    assert results[0].status is CheckStatus.FLAKY


def test_timeout_removes_the_container(copy: Workspace) -> None:
    sandbox = DockerSandbox(copy, IMAGE, Limits(timeout_seconds=5))

    result = sandbox.run("sleep 60")
    left = subprocess.run(
        ["docker", "ps", "--all", "--quiet", "--filter", f"name={NAME_PREFIX}"],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.timed_out
    assert not result.passed
    assert left.stdout.strip() == ""


def test_no_network_by_default(sandbox: DockerSandbox) -> None:
    result = sandbox.run(
        'python -c "import socket; '
        "socket.create_connection(('1.1.1.1', 443), timeout=3)\""
    )

    assert not result.passed
    assert "Network is unreachable" in result.output


def test_runs_without_root(sandbox: DockerSandbox) -> None:
    assert sandbox.run("id -u").output.strip() == "1000"


def test_host_keys_are_not_passed_in(
    sandbox: DockerSandbox, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "not-a-real-key")

    assert sandbox.run('test -z "$GEMINI_API_KEY"').passed


def test_changes_stay_in_the_copy(
    sandbox: DockerSandbox, copy: Workspace, tmp_path: Path
) -> None:
    assert sandbox.run("echo changed > code.txt").passed

    assert (copy.repo / "code.txt").read_text(encoding="utf-8").strip() == "changed"
    assert (tmp_path / "code.txt").read_text(encoding="utf-8") == "original"


def test_home_is_kept_between_commands(sandbox: DockerSandbox) -> None:
    assert sandbox.run('echo kept > "$HOME/note"').passed

    assert "kept" in sandbox.run('cat "$HOME/note"').output


def test_docker_problem_is_not_a_failed_check(copy: Workspace) -> None:
    sandbox = DockerSandbox(copy, "Not A Valid Image")

    with pytest.raises(SandboxError):
        sandbox.run("true")


def test_limits_are_requested(copy: Workspace) -> None:
    limits = Limits(memory_mb=256, cpus=0.5, processes=64)
    args = DockerSandbox(copy, IMAGE, limits)._create_args("name", "true", False)
    pairs = set(zip(args, args[1:], strict=False))

    assert ("--memory", "256m") in pairs
    assert ("--cpus", "0.5") in pairs
    assert ("--pids-limit", "64") in pairs
    assert ("--cap-drop", "ALL") in pairs
    assert ("--security-opt", "no-new-privileges") in pairs
