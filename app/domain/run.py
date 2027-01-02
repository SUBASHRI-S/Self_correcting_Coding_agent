"""Tasks, limits and the final report of a run."""

from pydantic import BaseModel, ConfigDict, Field


class Task(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(min_length=1)
    description: str = Field(min_length=1)
    check: str = Field(min_length=1)
    depends_on: tuple[str, ...] = ()


class RunLimits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    max_attempts_per_task: int = Field(default=3, gt=0)
    max_model_calls: int = Field(default=200, gt=0)


class RunReport(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: str  # "done" or "stopped"
    reason: str
    done: tuple[str, ...]
    not_done: tuple[str, ...]
    evidence: tuple[str, ...]
    next_options: tuple[str, ...]
    model_calls: int
