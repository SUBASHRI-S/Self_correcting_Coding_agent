"""Load and check the settings file. The .env file is never read here."""

from enum import StrEnum
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError

DEFAULT_CONFIG_PATH = Path(__file__).resolve().parents[2] / "config" / "settings.yaml"


class ConfigError(Exception):
    """The settings file is missing or wrong."""


class Provider(StrEnum):
    GEMINI = "gemini"
    GROQ = "groq"
    OLLAMA = "ollama"


class Models(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, str_strip_whitespace=True)

    fast: str = Field(min_length=1)
    strong: str = Field(min_length=1)


class Settings(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    provider: Provider
    models: Models
    max_attempts_per_level: int = Field(gt=0, strict=True)
    max_candidates: int = Field(gt=0, strict=True)
    max_parallel_tasks: int = Field(gt=0, strict=True)
    max_model_calls_per_run: int = Field(gt=0, strict=True)
    command_timeout_seconds: int = Field(gt=0, strict=True)
    memory_limit_mb: int = Field(default=1024, ge=64, strict=True)
    cpu_limit: float = Field(default=1.0, gt=0, strict=True, allow_inf_nan=False)


def load_settings(path: Path = DEFAULT_CONFIG_PATH) -> Settings:
    """Read the YAML file at path and return checked settings."""
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError) as error:
        raise ConfigError(f"Cannot read settings file: {path}") from error
    except (yaml.YAMLError, ValueError) as error:
        # PyYAML raises ValueError for impossible values such as the date 2026-13-45.
        raise ConfigError(f"Settings file is not valid YAML: {path}") from error

    try:
        return Settings.model_validate(data)
    except ValidationError as error:
        # Report field names and reasons only, never the values in the file.
        problems = "; ".join(
            f"{'.'.join(str(part) for part in item['loc']) or 'file'}: {item['msg']}"
            for item in error.errors()
        )
        raise ConfigError(f"Invalid settings in {path}: {problems}") from error
