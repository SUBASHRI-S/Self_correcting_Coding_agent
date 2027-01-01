# Build plan (one task at a time, commit when the check passes)
| Milestone | ID | Build | Check |
|---|---|---|---|
| Safe base | T1 | Skeleton, config, CLI | `agents --help` |
| | T2 | Sandbox, shell and check runner | Pass and fail detected |
| | T3 | Git checkpoints, rollback, audit log | Original branch unchanged |
| Loop | T4 | Graph with fake model, limits | F6, F7, F15 |
| | T5 | Builder with real tools | L1 |
| Reasoning | T6 | Investigator and Diagnoser | L2 |
| | T7 | Stuck detection and escape ladder levels 1 to 4 | Stuck fixtures |
| | T8 | Planner, task graph, replanning, Tester, approvals | L3 |
| | T9 | Reviewer, Release agent, resume | F13, F14, F16 |
| Scale | T10 | Candidate fixes and parallel worktrees | F10, F11 |
| | T11 | Node and Java profiles, long upgrade goals | L4 |
| | T12 | Lessons and evaluation | F12, results table |

Do not start a milestone until the previous one passes. After T7 you have a demonstrable project.

## Later
- Settings file outside the source folder (T1 review, finding 5): the default path `config/settings.yaml` is found relative to the source code. It works with `uv sync`, but a built package would not include it. Fix before installing the tool anywhere outside this folder.
- Command output (T2 review): the temporary output file and writes into the copied folder have no size limit.
- Temporary copies (T2 review): a failed delete is silent. Warn with the folder path.
- Settings to sandbox limits (T2 review): pass `command_timeout_seconds`, `memory_limit_mb` and `cpu_limit` into the sandbox when `run` is connected (T4).
- Linux hosts (T2 review): the container user 1000 may not be able to write to the copied folder.
