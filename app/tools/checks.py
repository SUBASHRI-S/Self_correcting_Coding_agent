"""Run setup and check commands. Exit codes decide results, never a model."""

from collections.abc import Sequence
from typing import Protocol

from app.domain.checks import CheckResult, CheckStatus, CommandResult, Profile


class Runner(Protocol):
    def run(self, command: str, *, network: bool = False) -> CommandResult: ...


class SetupError(Exception):
    """A setup command failed, so checks cannot be trusted."""


def run_setup(runner: Runner, profile: Profile) -> None:
    """Run setup commands. Only these get network access."""
    for command in profile.setup:
        result = runner.run(command, network=True)
        if not result.passed:
            raise SetupError(f"Setup failed: {command}\n{result.output}")


def run_check(runner: Runner, command: str) -> CheckResult:
    """Run one check. A check that does not pass is run a second time."""
    first = runner.run(command)
    if first.passed:
        return CheckResult(command=command, status=CheckStatus.PASSED, runs=(first,))

    second = runner.run(command)
    if second.passed:
        status = CheckStatus.FLAKY
    elif first.timed_out or second.timed_out:
        status = CheckStatus.TIMED_OUT
    else:
        status = CheckStatus.FAILED
    return CheckResult(command=command, status=status, runs=(first, second))


def run_checks(runner: Runner, profile: Profile) -> list[CheckResult]:
    return [run_check(runner, command) for command in profile.checks]


def all_passed(results: Sequence[CheckResult]) -> bool:
    """No results means nothing was proven, so that is not a pass."""
    return bool(results) and all(r.status is CheckStatus.PASSED for r in results)
