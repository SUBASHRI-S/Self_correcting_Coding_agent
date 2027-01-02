"""Turn a model reply into file changes inside the copied project."""

from pathlib import Path

from pydantic import BaseModel, ConfigDict, ValidationError


class EditError(Exception):
    """The reply cannot be used."""


class Edits(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    files: dict[str, str | None]  # new content, or None to delete the file


def apply_edits(work_tree: Path, reply: str) -> None:
    """Check every path first, then write. Nothing may leave the work tree."""
    try:
        edits = Edits.model_validate_json(reply)
    except ValidationError as error:
        raise EditError("reply is not a valid list of file changes") from error

    root = work_tree.resolve()
    targets: list[tuple[Path, str | None]] = []
    for name, content in edits.files.items():
        try:
            path = (root / name).resolve()
        except (OSError, ValueError) as error:
            raise EditError(f"bad path: {name!r}") from error
        if path == root or not path.is_relative_to(root):
            raise EditError(f"path is outside the project: {name}")
        if ".git" in (part.lower() for part in path.relative_to(root).parts):
            raise EditError(f"Git files cannot be edited: {name}")
        targets.append((path, content))

    try:
        for path, content in targets:
            if content is None:
                path.unlink(missing_ok=True)
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(content, encoding="utf-8", newline="")
    except (OSError, UnicodeEncodeError) as error:
        raise EditError(f"could not write a file: {error}") from error
