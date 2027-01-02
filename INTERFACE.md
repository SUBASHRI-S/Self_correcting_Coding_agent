# Interface
```
agents run <repo> --goal "..." [--check "pytest -q"] [--config <file>] [--image <name>] [--setup "..."] [--investigate]
agents resume <run_id>
agents report <run_id>
agents lessons list
agents publish <run_id>
```
Exit codes: 0 goal met, 1 stopped and needs help, 2 baseline or setup problem.
The command line is the interface for version 1.
