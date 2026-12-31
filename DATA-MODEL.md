# Data model
| Object | Fields |
|---|---|
| Run | id, repo, goal, level, base_commit, branch, status, budget_used |
| Profile | image, setup, checks, report_path, protected |
| Task | id, description, depends_on, check, status, checkpoint |
| Hypothesis | task_id, claim, evidence, result |
| Attempt | task_id, strategy_level, patch_hash, result, error_signature |
| Lesson | error_signature, project_type, failed, worked, run_id |
| AuditEvent | time, actor, action, detail, previous_hash, hash |

Files in `runs/<id>/`; lessons in `memory/lessons.sqlite`. Lessons are hints from verified runs only.
