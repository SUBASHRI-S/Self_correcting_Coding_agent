# Architecture

## Stack
Python 3.13, LangGraph with SQLite checkpointer, LangChain chat models, MCP, Pydantic, Typer, Git worktrees, Docker, pytest, Ruff, mypy.

## Flow
```mermaid
flowchart TD
  A[Discover] --> B[Investigate] --> C[Design checks] --> D[Approve] --> E[Baseline and plan]
  E --> F[Ready tasks] --> G[Build in worktree] --> H[Tester and checks]
  H -->|pass| I[Review] -->|accept| J[Checkpoint and merge]
  H -->|fail| K[Diagnose and roll back]
  I -->|reject| K
  K --> S{Stuck?}
  S -->|no| G
  S -->|yes| L[Escape ladder] --> F
  J --> M{All tasks done?}
  M -->|no| F
  M -->|yes| N[Full verification] -->|pass| O[Report and approval]
  N -->|fail| Q[Binary search for bad checkpoint] --> K
```

## Rules
- A model never decides that a check passed.
- Merge parallel work one branch at a time and re-run checks after each.
- Run a failing check twice; report flaky tests instead of chasing them.
- After rollback, mark dependent tasks as not done.
- Approval uses `interrupt()`; a resumed node runs from its start, so no side effect comes before it.

## Framework independence
A profile holds `image`, `setup`, `checks`, `report_path`, `protected`. Agents are the same for every language.

## Sandbox
Copy of the repository, non-root container, time, memory and CPU limits, no host secrets, no Docker socket, network only for dependency setup unless approved.

## Folders
```
app/{cli,graph,agents,tools,domain,sandbox,memory,core}
evals/  fixtures/  tests/  runs/
```
`domain` imports nothing from other app folders.
