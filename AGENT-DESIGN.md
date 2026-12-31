# Agent design

## Agents
Orchestrator, Investigator, Planner, Builder, Tester, Reviewer, Diagnoser and Release agent. AGENT-ROLES.md defines each; WORKFLOW.md defines approvals.

## Real work, not fixed steps
Inside the sandbox each agent works in a loop: think, use a tool, read the result, adjust. Tools: list, search, read, edit by patch, run shell command, read test report, Git history and diff, documentation through MCP. Only checks, checkpoints, limits and permissions are fixed code.

## Stuck detection
Any one of: same error signature twice; identical or reverted patch; same action three times; no new passing check after 3 attempts; agents handing a task back and forth.

## Escape ladder (move up one level each time)
1. Gather more evidence: add logging, narrow the reproduction
2. Require a new hypothesis that differs from all recorded ones
3. Split the task into smaller tasks
4. Replan, questioning an earlier design choice
5. Try up to 3 candidate approaches in separate worktrees
6. Use the stronger model
7. Ask the human, with evidence and options

## Choosing a candidate
Passes all checks, then no protected changes, then reviewer verdict, then smallest diff.

## Context
Each agent gets: goal, its task, relevant files, latest failure and a short record of failed approaches. Summarise long logs and keep the full log on disk.

## Models
`fast` for reading and summaries, `strong` for planning, diagnosis and review. Both set in configuration.
