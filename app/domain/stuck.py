"""Notice when a task is stuck. Fixed rules, never a model.

Level 0 is normal work. Each time a task is stuck it moves up one level:
1 gather evidence, 2 require a different idea, 3 split the task, 4 replan.
Stuck again after level 4 means stop and ask the person.
"""

import hashlib
import re
from collections.abc import Sequence

from pydantic import BaseModel, ConfigDict

SPLIT_LEVEL = 3
REPLAN_LEVEL = 4
ADVICE = {
    1: "Gather more evidence before editing: add a temporary print or run a "
    "smaller reproduction, then remove it.",
    2: "Use a different cause and approach from every one already recorded.",
}
# Parts of test output that differ between identical failures.
NOISE = re.compile(r"0x[0-9a-fA-F]+|\bin [0-9.]+s\b|/tmp/\S+")


class Ladder(BaseModel):
    model_config = ConfigDict(frozen=True)

    level: int = 0
    attempts: int = 0  # failed attempts at this level
    signatures: tuple[str, ...] = ()  # errors seen at this level
    trees: tuple[str, ...] = ()  # results of every failed change


def error_signature(problems: Sequence[str], output: str) -> str:
    """The same failure gives the same signature, whatever the timings."""
    lines = [
        line.strip()
        for line in output.splitlines()
        if line.startswith(("E ", "FAILED", "ERROR"))
    ]
    text = "\n".join([*sorted(problems), *(lines or output.split("\n"))])
    return hashlib.sha256(NOISE.sub("", text).encode("utf-8", "replace")).hexdigest()


def record_failure(
    ladder: Ladder,
    *,
    signature: str,
    tree: str,
    unchanged: bool,
    repeated_action: bool,
    max_attempts: int,
) -> tuple[Ladder, str]:
    """Add a failed attempt. A non-empty reason means the level went up."""
    attempts = ladder.attempts + 1
    reasons: list[str] = []
    if signature in ladder.signatures:
        reasons.append("the same error appeared twice")
    if unchanged:
        reasons.append("the attempt changed nothing")
    elif tree in ladder.trees:
        reasons.append("an earlier change was repeated")
    if repeated_action:
        reasons.append("the same action was used three times")
    if attempts >= max_attempts:
        reasons.append(f"no new passing check after {attempts} attempts")

    trees = (*ladder.trees, tree)
    if reasons:
        return Ladder(level=ladder.level + 1, trees=trees), "; ".join(reasons)
    return (
        Ladder(
            level=ladder.level,
            attempts=attempts,
            signatures=(*ladder.signatures, signature),
            trees=trees,
        ),
        "",
    )
