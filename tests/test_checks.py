import pytest

from app.domain.checks import CheckStatus, CommandResult, Profile
from app.tools.checks import (
    SetupError,
    all_passed,
    run_check,
    run_checks,
    run_setup,
)

PASS: int | None = 0
FAIL: int | None = 1
TIMEOUT: int | None = None


class FakeRunner:
    def __init__(self, *exit_codes: int | None) -> None:
        self.exit_codes = list(exit_codes)
        self.calls: list[tuple[str, bool]] = []

    def run(self, command: str, *, network: bool = False) -> CommandResult:
        self.calls.append((command, network))
        code = self.exit_codes.pop(0)
        return CommandResult(
            command=command, exit_code=code, output="", timed_out=code is None
        )


@pytest.mark.parametrize(
    ("codes", "status"),
    [
        ((PASS,), CheckStatus.PASSED),
        ((FAIL, FAIL), CheckStatus.FAILED),
        ((FAIL, PASS), CheckStatus.FLAKY),
        ((TIMEOUT, TIMEOUT), CheckStatus.TIMED_OUT),
        ((TIMEOUT, PASS), CheckStatus.FLAKY),
    ],
)
def test_check_status(codes: tuple[int | None, ...], status: CheckStatus) -> None:
    runner = FakeRunner(*codes)

    result = run_check(runner, "pytest")

    assert result.status is status
    assert len(runner.calls) == len(codes)
    assert all_passed([result]) is (status is CheckStatus.PASSED)


def test_no_results_is_not_a_pass() -> None:
    assert all_passed([]) is False


def test_only_setup_gets_network() -> None:
    profile = Profile(image="x", setup=("install",), checks=("test",))
    runner = FakeRunner(PASS, PASS)

    run_setup(runner, profile)
    run_checks(runner, profile)

    assert runner.calls == [("install", True), ("test", False)]


def test_failed_setup_stops() -> None:
    profile = Profile(image="x", setup=("first", "second"), checks=("test",))
    runner = FakeRunner(FAIL)

    with pytest.raises(SetupError, match="first"):
        run_setup(runner, profile)

    assert len(runner.calls) == 1
