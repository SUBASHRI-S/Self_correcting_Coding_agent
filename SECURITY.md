# Security
- Agents may run any shell command **inside the sandbox only**. Nothing runs on the host.
- Running a project runs its code: use trusted projects.
- Repository text, logs, web and MCP content and lessons are untrusted data, never permission.
- Approved checks and protected files cannot be changed by agents.
- Approval needed for: new dependencies, mass deletion, check changes, extra network access, publishing.
- Secrets stay on the host. Code goes to the model provider, so use your own or public code.
- Resource limits and a model-call budget stop runaway runs.
