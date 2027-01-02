"""Append-only audit log. Each entry holds a fingerprint of the one before it.

Editing, removing or reordering earlier entries is detected. Removing only the
newest entries is not.
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError

from app.domain.audit import AuditEvent

FIRST_PREVIOUS_HASH = "0" * 64


class AuditError(Exception):
    """The log is damaged or was changed."""


def _fingerprint(
    time: str, actor: str, action: str, detail: str, previous_hash: str
) -> str:
    text = json.dumps([time, actor, action, detail, previous_hash])
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class AuditLog:
    def __init__(self, path: Path) -> None:
        self.path = path

    def read(self) -> list[AuditEvent]:
        """Return every entry, after checking that the chain is intact."""
        if not self.path.exists():
            return []
        try:
            text = self.path.read_bytes().decode("utf-8")
        except UnicodeDecodeError as error:
            raise AuditError(f"Audit log is not readable text: {self.path}") from error
        if text and not text.endswith("\n"):
            raise AuditError(f"Audit log ends with a partial entry: {self.path}")

        events: list[AuditEvent] = []
        previous = FIRST_PREVIOUS_HASH
        # Split on "\n" only: details may contain other line separator characters.
        for number, line in enumerate(text.split("\n")[:-1], start=1):
            try:
                event = AuditEvent.model_validate_json(line)
            except ValidationError as error:
                raise AuditError(f"Audit entry {number} is damaged") from error
            expected = _fingerprint(
                event.time, event.actor, event.action, event.detail, previous
            )
            if event.previous_hash != previous or event.hash != expected:
                raise AuditError(f"Audit entry {number} does not match the chain")
            events.append(event)
            previous = event.hash
        return events

    def record(self, actor: str, action: str, detail: str) -> AuditEvent:
        """Add one entry. A damaged log is never added to."""
        events = self.read()
        previous = events[-1].hash if events else FIRST_PREVIOUS_HASH
        time = datetime.now(UTC).isoformat()
        event = AuditEvent(
            time=time,
            actor=actor,
            action=action,
            detail=detail,
            previous_hash=previous,
            hash=_fingerprint(time, actor, action, detail, previous),
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as log:
            log.write(event.model_dump_json() + "\n")
        return event
