# Product requirements

## Purpose
A team of agents that completes whole software goals, not single edits: build a feature, fix a failing system, upgrade or migrate a project. It plans, acts, verifies, recovers and reports.

## Input
A Git repository, a goal in plain English, and acceptance checks (commands that exit 0 on success). If checks are missing, the team writes proposed tests and checks, and the user approves them before any code change.

## Capability levels (each must pass before the next)
| Level | Example goal |
|---|---|
| L1 | Fix one failing test |
| L2 | Fix a bug reported in plain English, writing the reproducing test |
| L3 | Add a feature across several files with new tests |
| L4 | Upgrade or migrate a project through many dependent steps |

## Requirements
| ID | Requirement | Acceptance |
|---|---|---|
| F1 | Discover language, build and test commands | Python, Node and Java fixtures |
| F2 | Record baseline results before editing | Saved |
| F3 | Break the goal into a task graph with dependencies and a check per task | Plan file |
| F4 | Investigate with search, code reading, commands and documentation | Trace shows evidence before edits |
| F5 | Checkpoint every accepted task | Git history |
| F6 | Detect disturbance: failed check, lost or skipped test, protected file changed | Tests |
| F7 | Find the causing change, roll back to before it, redo dependants | Injected regression test |
| F8 | Detect being stuck and switch strategy | Stuck fixtures |
| F9 | Replan when a finding breaks an assumption | Test |
| F10 | Compare several candidate fixes for hard failures | Best passing patch chosen by rules |
| F11 | Run independent tasks in parallel, then verify the merge | Conflict test |
| F12 | Save and reuse verified lessons | With and without comparison |
| F13 | Approval for risky actions | Tests |
| F14 | Audit log, resume, untouched original branch | Kill and resume |
| F15 | Stop at limits with a useful report: done, not done, evidence, next options | Impossible-goal fixture |

| F16 | Commit, push and pull request only after approval of the exact diff | Changed diff needs new approval |

## Honest limits
No agent solves everything or never gets stuck. This one must notice, change approach, and finally ask with a clear report. It never claims success unless all approved checks pass, and passing checks prove only what they test.

## Targets to measure
At least 40 tasks across L1 to L4 and three languages: success, false success (target zero), recovery after a failed attempt, model calls, time. Compare: single agent, team, team with lessons.
