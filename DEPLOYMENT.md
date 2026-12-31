# Running and release
Local tool: `uv sync`, copy `.env.example` to `.env`, set the model in `config/settings.yaml`, start Docker.
Release when Ruff, mypy and tests pass; tag it and publish measured results. To undo a run, delete its branch.
