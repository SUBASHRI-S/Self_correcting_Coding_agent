"""Data types for running a project's checks."""

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class Profile(BaseModel):
    """How to set up and check one project, in any language."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    image: str = Field(min_length=1)
    setup: tuple[str, ...] = ()
    checks: tuple[str, ...] = Field(min_length=1)
    report_path: str | None = None
    protected: tuple[str, ...] = ()


class CommandResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    command: str
    exit_code: int | None  # None when the command timed out
    output: str
    timed_out: bool = False

    @property
    def passed(self) -> bool:
        return not self.timed_out and self.exit_code == 0


class CheckStatus(StrEnum):
    PASSED = "passed"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    FLAKY = "flaky"  # failed once, then passed: not counted as a pass


class CheckResult(BaseModel):
    model_config = ConfigDict(frozen=True)

    command: str
    status: CheckStatus
    runs: tuple[CommandResult, ...]
