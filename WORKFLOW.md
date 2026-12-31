# Workflow and permissions

## One run
1. Investigator examines. 2. Planner proposes. 3. **You approve the plan and checks.**
4. For each task: Builder, then Tester, then Reviewer. A failure goes to the Diagnoser, then rollback and retry.
5. Tester runs full verification. 6. **You approve.** 7. Release agent commits and pushes.

## Git approval rule
Local checkpoints are automatic, on a temporary branch in the sandbox copy, and are never pushed. They make rollback possible. **Any commit to your branch, any push and any pull request needs your approval.** The approval is tied to a hash of the diff; if the diff changes, ask again.

## Permissions
| Action | Permission |
|---|---|
| Read, search, edit and test in the sandbox | Automatic |
| New dependency, mass deletion, change to checks, extra network | Ask |
| Commit to your branch, push, pull request | Ask every time |
| Force push, push to main, run on the host | Never |

Publishing is done by fixed code outside the sandbox, which holds the token and checks the approval. Agents cannot call Git push themselves.

## Working efficiently
- Plan before large changes; skip heavy planning for a one-line fix.
- Run focused tests often and the full suite before review.
- Use the fast model for search and summaries, the strong one for planning and review.
- Summarise long context; keep full logs on disk.
- Keep project facts (commands, conventions) in `runs/project-notes.md` and reuse them.
- Run agents in parallel only for independent tasks.
