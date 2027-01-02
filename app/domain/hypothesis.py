"""Ideas about the cause of a problem, and the evidence for them."""

from pydantic import BaseModel, ConfigDict


class Hypothesis(BaseModel):
    model_config = ConfigDict(frozen=True)

    task_id: str
    claim: str
    evidence: str
    approach: str
    result: str = "untested"  # "untested", "worked" or "failed"


class Finding(BaseModel):
    """What the Investigator reports, including a test that shows the bug."""

    model_config = ConfigDict(frozen=True)

    claim: str
    evidence: str
    test_path: str
    test_content: str
