from pathlib import Path

import pytest

from app.core.config import ConfigError, Provider, load_settings

VALID = """\
provider: gemini
models:
  fast: fast-model
  strong: strong-model
max_attempts_per_level: 3
max_candidates: 3
max_parallel_tasks: 2
max_model_calls_per_run: 200
command_timeout_seconds: 600
"""


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "settings.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_loads_valid_settings(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID))

    assert settings.provider is Provider.GEMINI
    assert settings.models.fast == "fast-model"
    assert settings.max_model_calls_per_run == 200


def test_project_settings_file_loads() -> None:
    assert load_settings().command_timeout_seconds > 0


def test_missing_file_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="Cannot read"):
        load_settings(tmp_path / "missing.yaml")


def test_broken_yaml_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_settings(write(tmp_path, "provider: [gemini"))


@pytest.mark.parametrize(
    ("old", "new", "field"),
    [
        ("provider: gemini", "provider: other", "provider"),
        ("max_candidates: 3", "max_candidates: 0", "max_candidates"),
        ("  fast: fast-model", '  fast: ""', "models.fast"),
        ("max_candidates: 3", "max_candidates: 3\nsurprise: 1", "surprise"),
    ],
)
def test_bad_value_is_rejected(
    tmp_path: Path, old: str, new: str, field: str
) -> None:
    with pytest.raises(ConfigError, match=field):
        load_settings(write(tmp_path, VALID.replace(old, new)))


def test_impossible_date_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="not valid YAML"):
        load_settings(write(tmp_path, VALID + "surprise: 2026-13-45\n"))


@pytest.mark.parametrize(
    "field",
    [
        "max_attempts_per_level",
        "max_candidates",
        "max_parallel_tasks",
        "max_model_calls_per_run",
        "command_timeout_seconds",
    ],
)
@pytest.mark.parametrize("value", ["true", '"3"', "3.0"])
def test_limit_must_be_a_whole_number(
    tmp_path: Path, field: str, value: str
) -> None:
    lines = [
        f"{field}: {value}" if line.startswith(f"{field}:") else line
        for line in VALID.splitlines()
    ]

    with pytest.raises(ConfigError, match=field):
        load_settings(write(tmp_path, "\n".join(lines)))


@pytest.mark.parametrize("name", ["fast", "strong"])
def test_blank_model_name_is_rejected(tmp_path: Path, name: str) -> None:
    text = VALID.replace(f"{name}: {name}-model", f'{name}: "   "')

    with pytest.raises(ConfigError, match=f"models.{name}"):
        load_settings(write(tmp_path, text))


def test_limits_have_defaults(tmp_path: Path) -> None:
    settings = load_settings(write(tmp_path, VALID))

    assert settings.memory_limit_mb == 1024
    assert settings.cpu_limit == 1.0


@pytest.mark.parametrize(
    "line",
    ["memory_limit_mb: 0", "memory_limit_mb: true", "cpu_limit: 0", "cpu_limit: .inf"],
)
def test_bad_limit_is_rejected(tmp_path: Path, line: str) -> None:
    field = line.split(":")[0]

    with pytest.raises(ConfigError, match=field):
        load_settings(write(tmp_path, VALID + line + "\n"))
