"""One entry in the audit log."""

from pydantic import BaseModel, ConfigDict


class AuditEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    time: str
    actor: str
    action: str
    detail: str
    previous_hash: str
    hash: str
