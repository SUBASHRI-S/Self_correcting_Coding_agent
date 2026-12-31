# Self-Correcting Agents

Give a team of agents a project, a goal and a check command. They change the code, verify it, detect when something breaks, roll back to the step that caused it and try another way. Works with any language or framework that can be checked by a command in a container.

Read PRODUCT-REQUIREMENTS, AGENT-DESIGN, AGENT-ROLES, WORKFLOW, ARCHITECTURE, TASKS. AI agents start with AGENTS.md.

Idea developed from the Dependency Upgrade Advisor in awesome-llm-apps (Apache-2.0); this is a new design. Keep licence notices for any copied code.

You need Python 3.13, uv, Git, Docker and a tool-calling model (free Gemini or Groq tier, or Ollama).
