"""Run shell commands inside a locked-down Docker container."""

import json
import subprocess
import tempfile
import uuid
from dataclasses import dataclass
from typing import IO

from app.domain.checks import CommandResult
from app.sandbox.workspace import Workspace

NAME_PREFIX = "agents-sandbox-"
MAX_OUTPUT_BYTES = 20_000
DOCKER_TIMEOUT_SECONDS = 600  # for Docker itself, including image download


class SandboxError(Exception):
    """Docker could not run the command. This is not a failed check."""


@dataclass(frozen=True)
class Limits:
    timeout_seconds: int = 600
    memory_mb: int = 1024
    cpus: float = 1.0
    processes: int = 256


def _docker(*args: str) -> str:
    """Run a Docker management command and return what it printed."""
    try:
        done = subprocess.run(
            ["docker", *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=DOCKER_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SandboxError(f"Docker did not respond: {error}") from error
    if done.returncode != 0:
        raise SandboxError(f"docker {args[0]} failed: {done.stderr.strip()}")
    return done.stdout


def _tail(log: IO[bytes]) -> str:
    size = log.seek(0, 2)
    log.seek(max(0, size - MAX_OUTPUT_BYTES))
    text = log.read().decode("utf-8", errors="replace")
    if size > MAX_OUTPUT_BYTES:
        return "[earlier output cut]\n" + text
    return text


class DockerSandbox:
    def __init__(
        self, workspace: Workspace, image: str, limits: Limits | None = None
    ) -> None:
        self.workspace = workspace
        self.image = image
        self.limits = limits or Limits()

    def _create_args(self, name: str, command: str, network: bool) -> list[str]:
        # No host environment variables and no Docker socket are passed in.
        script = 'export PATH="$HOME/.local/bin:$PATH"\n' + command
        repo = self.workspace.repo
        home = self.workspace.home
        return [
            "create",
            "--name", name,
            "--init",
            "--log-opt", "max-size=10m",
            "--user", "1000:1000",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--memory", f"{self.limits.memory_mb}m",
            "--memory-swap", f"{self.limits.memory_mb}m",
            "--cpus", str(self.limits.cpus),
            "--pids-limit", str(self.limits.processes),
            "--network", "bridge" if network else "none",
            "--mount", f"type=bind,source={repo},target=/workspace",
            "--mount", f"type=bind,source={home},target=/sandbox-home",
            "--workdir", "/workspace",
            "--env", "HOME=/sandbox-home",
            "--entrypoint", "sh",
            self.image,
            "-c", script,
        ]  # fmt: skip

    def run(self, command: str, *, network: bool = False) -> CommandResult:
        """Run one command in a fresh container, then remove the container."""
        name = NAME_PREFIX + uuid.uuid4().hex
        _docker(*self._create_args(name, command, network))
        try:
            with tempfile.TemporaryFile() as log:
                try:
                    subprocess.run(
                        ["docker", "start", "--attach", name],
                        stdout=log,
                        stderr=subprocess.STDOUT,
                        timeout=self.limits.timeout_seconds,
                        check=False,
                    )
                except subprocess.TimeoutExpired:
                    return CommandResult(
                        command=command,
                        exit_code=None,
                        output=_tail(log),
                        timed_out=True,
                    )
                except OSError as error:
                    raise SandboxError(f"Cannot start Docker: {error}") from error

                state = json.loads(
                    _docker("inspect", "--format", "{{json .State}}", name)
                )
                if state["Status"] != "exited" or state["Error"]:
                    raise SandboxError(f"Container did not run: {_tail(log)}")
                return CommandResult(
                    command=command,
                    exit_code=int(state["ExitCode"]),
                    output=_tail(log),
                )
        finally:
            # Also stops a container that is still running after a timeout.
            _docker("rm", "--force", name)
