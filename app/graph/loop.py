"""The main loop: build, check, save or roll back, then verify everything."""

import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph

from app.agents.builder import Builder, ReplyBuilder
from app.agents.diagnoser import Diagnoser
from app.domain.disturbance import SuiteResults, find_disturbances
from app.domain.run import RunLimits, RunReport, Task
from app.memory.audit import AuditLog
from app.sandbox.docker import SandboxError
from app.tools.checks import Runner, run_check
from app.tools.git import Checkpoints, GitError
from app.tools.test_report import read_report, remove_report

ACTOR = "loop"


class State(TypedDict):
    base: str  # checkpoint of the untouched copy
    baseline: dict[str, Any]  # check -> test results before any change
    history: list[dict[str, Any]]  # accepted tasks, oldest first
    attempts: dict[str, int]
    failures: dict[str, list[str]]
    hypotheses: list[dict[str, Any]]
    evidence: list[str]
    model_calls: int
    stop_reason: str
    verified: bool
    report: dict[str, Any]


Update = dict[str, Any]


def _check_tasks(tasks: Sequence[Task]) -> None:
    ids = [task.id for task in tasks]
    if not ids or len(ids) != len(set(ids)):
        raise ValueError("Tasks must be given, each with a different id")
    reachable: set[str] = set()
    while len(reachable) < len(ids):
        ready = {
            task.id
            for task in tasks
            if task.id not in reachable and reachable.issuperset(task.depends_on)
        }
        if not ready:
            raise ValueError("Task dependencies are missing or form a circle")
        reachable |= ready


def _load(results: dict[str, Any] | None) -> SuiteResults | None:
    return None if results is None else SuiteResults.model_validate(results)


def _dump(results: SuiteResults | None) -> dict[str, Any] | None:
    return None if results is None else results.model_dump(mode="json")


class _Loop:
    def __init__(
        self,
        tasks: Sequence[Task],
        builder: Builder,
        runner: Runner,
        checkpoints: Checkpoints,
        audit: AuditLog,
        limits: RunLimits,
        report_path: str | None,
        protected: Sequence[str],
        diagnoser: Diagnoser | None,
    ) -> None:
        self.diagnoser = diagnoser
        self.tasks = tuple(tasks)
        self.builder = builder
        self.last_output = ""
        self.runner = runner
        self.checkpoints = checkpoints
        self.audit = audit
        self.limits = limits
        self.report_path = report_path
        self.protected = tuple(protected)

    # Helpers

    def _run(self, check: str) -> tuple[str, SuiteResults | None]:
        work = self.checkpoints.work_tree
        if self.report_path:
            remove_report(work, self.report_path)
        result = run_check(self.runner, check)
        status = result.status.value
        self.last_output = result.runs[-1].output[-2000:]
        results = None
        if self.report_path:
            results = read_report(work, self.report_path)
            remove_report(work, self.report_path)
        return status, results

    def _known(self, state: State, check: str) -> SuiteResults | None:
        """The last accepted results for a check."""
        tasks = {task.id: task for task in self.tasks}
        for entry in reversed(state["history"]):
            if tasks[entry["task"]].check == check:
                return _load(entry["results"])
        return _load(state["baseline"][check])

    def _head(self, state: State) -> str:
        history = state["history"]
        return str(history[-1]["checkpoint"]) if history else state["base"]

    def _done(self, state: State) -> list[str]:
        return [str(entry["task"]) for entry in state["history"]]

    # Graph steps

    def build(self, state: State) -> Update:
        done = self._done(state)
        task = next(
            t
            for t in self.tasks
            if t.id not in done and set(done).issuperset(t.depends_on)
        )
        attempts = state["attempts"].get(task.id, 0)
        if attempts >= self.limits.max_attempts_per_task:
            return {"stop_reason": f"attempt limit reached on task {task.id}"}
        if state["model_calls"] >= self.limits.max_model_calls:
            return {"stop_reason": "model call limit reached"}

        failures = state["failures"].get(task.id, [])
        prompt = (
            f"Task: {task.description}\nCheck command: {task.check}\n"
            f"Earlier failures: {failures}"
        )
        built = self.builder.build(
            prompt, self.limits.max_model_calls - state["model_calls"]
        )
        update: Update = {
            "model_calls": state["model_calls"] + built.model_calls,
            "attempts": {**state["attempts"], task.id: attempts + 1},
        }

        stop_reason = built.error if built.fatal else ""
        feedback: list[str] = []
        results: SuiteResults | None = None
        try:
            if built.error:
                problems = [built.error]
            else:
                status, results = self._run(task.check)
                if status == "flaky":
                    stop_reason = f"flaky check on task {task.id}: {task.check}"
                problems = find_disturbances(
                    check_status=status,
                    before=self._known(state, task.check),
                    after=results,
                    changed_files=self.checkpoints.changed_files(),
                    protected=self.protected,
                )
                if status != "passed":
                    feedback = [f"check output:\n{self.last_output}"]
            if not problems:
                checkpoint = self.checkpoints.save(f"task {task.id}")
                entry = {
                    "task": task.id,
                    "checkpoint": checkpoint,
                    "results": _dump(results),
                }
                update["history"] = [*state["history"], entry]
                update["hypotheses"] = self._settle(state, task.id, "worked")
                return update
        except GitError as error:
            problems = [str(error)]
        except SandboxError as error:
            problems = [str(error)]
            stop_reason = f"Docker problem: {error}"

        self.checkpoints.rollback(self._head(state))
        note = f"task {task.id}, attempt {attempts + 1}: {'; '.join(problems)}"
        self.audit.record(ACTOR, "disturbance", note)
        # Only the latest problems are kept, so the prompt stays small.
        update["failures"] = {**state["failures"], task.id: [*problems, *feedback]}
        update["evidence"] = [*state["evidence"], note]
        update["hypotheses"] = self._settle(state, task.id, "failed")
        if stop_reason:
            update["stop_reason"] = stop_reason
        elif attempts + 1 < self.limits.max_attempts_per_task:
            self._diagnose(state, task, [*problems, *feedback], update)
        return update

    def _settle(self, state: State, task_id: str, result: str) -> list[dict[str, Any]]:
        """Record whether the idea used in this attempt worked."""
        return [
            {**idea, "result": result}
            if idea["task_id"] == task_id and idea["result"] == "untested"
            else idea
            for idea in state["hypotheses"]
        ]

    def _diagnose(
        self, state: State, task: Task, problems: list[str], update: Update
    ) -> None:
        left = self.limits.max_model_calls - update["model_calls"]
        if self.diagnoser is None or left <= 0:
            return
        tried = [
            str(idea["approach"])
            for idea in update["hypotheses"]
            if idea["task_id"] == task.id
        ]
        found = self.diagnoser.diagnose(
            task.id,
            f"Task: {task.description}\nCheck command: {task.check}\n"
            f"Why the attempt failed: {problems}",
            tried,
            left,
        )
        self.checkpoints.rollback(self._head(state))  # keeps nothing it ran
        update["model_calls"] += found.model_calls
        if found.fatal:
            update["stop_reason"] = found.error
        elif found.idea:
            idea = found.idea
            update["hypotheses"] = [*update["hypotheses"], idea.model_dump()]
            update["failures"][task.id].append(
                f"Try this new approach: {idea.approach} (cause: {idea.claim})"
            )
            self.audit.record(ACTOR, "hypothesis", f"{idea.claim}: {idea.approach}")


    def _problems_now(self, state: State, check: str) -> tuple[str, list[str]]:
        status, results = self._run(check)
        problems = find_disturbances(
            check_status=status, before=self._known(state, check), after=results
        )
        return status, problems

    def verify(self, state: State) -> Update:
        try:
            return self._verify(state)
        except SandboxError as error:
            self.checkpoints.rollback(self._head(state))
            return {"stop_reason": f"Docker problem: {error}"}

    def _verify(self, state: State) -> Update:
        head = self._head(state)
        for check in dict.fromkeys(task.check for task in self.tasks):
            status, problems = self._problems_now(state, check)
            self.checkpoints.rollback(head)  # removes files the check created
            if not problems:
                continue
            note = f"full verification, {check}: {'; '.join(problems)}"
            self.audit.record(ACTOR, "disturbance", note)
            evidence = [*state["evidence"], note]
            if status == "flaky":
                return {"evidence": evidence, "stop_reason": f"flaky check: {check}"}
            return self._undo_cause(state, check, evidence)
        return {"verified": True}

    def _undo_cause(self, state: State, check: str, evidence: list[str]) -> Update:
        """Binary search for the accepted task that broke a check."""
        history = state["history"]
        tasks = {task.id: task for task in self.tasks}
        good = max(
            i for i, e in enumerate(history) if tasks[e["task"]].check == check
        )
        bad = len(history) - 1
        if good == bad:
            reason = f"check passed when saved but fails now: {check}"
            return {"evidence": evidence, "stop_reason": reason}
        while bad - good > 1:
            middle = (good + bad) // 2
            self.checkpoints.rollback(history[middle]["checkpoint"])
            if self._problems_now(state, check)[1]:
                bad = middle
            else:
                good = middle

        culprit = str(history[bad]["task"])
        self.checkpoints.rollback(history[bad - 1]["checkpoint"])
        note = f"task {culprit} broke {check}; it and later tasks will be redone"
        self.audit.record(ACTOR, "regression", note)
        failures = state["failures"]
        return {
            "history": history[:bad],
            "failures": {
                **failures,
                culprit: [*failures.get(culprit, []), f"it broke: {check}"],
            },
            "evidence": [*evidence, note],
        }

    def report(self, state: State) -> Update:
        done = self._done(state)
        not_done = [task.id for task in self.tasks if task.id not in done]
        success = state["verified"] and not not_done
        report = RunReport(
            status="done" if success else "stopped",
            reason="all checks passed" if success else state["stop_reason"],
            done=tuple(done),
            not_done=tuple(not_done),
            evidence=tuple(state["evidence"]),
            next_options=()
            if success
            else (
                "read the evidence and fix the cause by hand",
                "split the unfinished task into smaller tasks",
                "run again with a higher limit",
            ),
            model_calls=state["model_calls"],
        )
        self.audit.record(ACTOR, "report", f"{report.status}: {report.reason}")
        return {"report": report.model_dump(mode="json")}

    # Routing

    def after_build(self, state: State) -> str:
        if state["stop_reason"]:
            return "report"
        return "build" if len(state["history"]) < len(self.tasks) else "verify"

    def after_verify(self, state: State) -> str:
        return "report" if state["stop_reason"] or state["verified"] else "build"

    def start(self) -> State:
        """Record the baseline before anything is edited."""
        base = self.checkpoints.start()
        baseline: dict[str, Any] = {}
        for check in dict.fromkeys(task.check for task in self.tasks):
            status, results = self._run(check)
            self.checkpoints.rollback(base)
            baseline[check] = _dump(results)
            self.audit.record(ACTOR, "baseline", f"{check}: {status}")
        return State(
            base=base,
            baseline=baseline,
            history=[],
            attempts={},
            failures={},
            hypotheses=[],
            evidence=[],
            model_calls=0,
            stop_reason="",
            verified=False,
            report={},
        )


def run_loop(
    *,
    tasks: Sequence[Task],
    model: BaseChatModel | None = None,
    builder: Builder | None = None,
    runner: Runner,
    checkpoints: Checkpoints,
    audit: AuditLog,
    database: Path,
    run_id: str,
    limits: RunLimits | None = None,
    report_path: str | None = None,
    protected: Sequence[str] = (),
    diagnoser: Diagnoser | None = None,
) -> RunReport:
    """Work through the tasks. The copy ends at the last good checkpoint."""
    _check_tasks(tasks)
    if builder is None:
        if model is None:
            raise ValueError("Give a model or a builder")
        builder = ReplyBuilder(model, checkpoints.work_tree)
    limits = limits or RunLimits()
    if database.resolve().is_relative_to(checkpoints.work_tree):
        raise ValueError("The state database must be outside the copied project")
    loop = _Loop(
        tasks, builder, runner, checkpoints, audit, limits, report_path, protected,
        diagnoser,
    )  # fmt: skip

    graph = StateGraph(State)
    graph.add_node("build", loop.build)
    graph.add_node("verify", loop.verify)
    graph.add_node("report", loop.report)
    graph.add_edge(START, "build")
    after_build = ["build", "verify", "report"]
    graph.add_conditional_edges("build", loop.after_build, after_build)
    graph.add_conditional_edges("verify", loop.after_verify, ["build", "report"])
    graph.add_edge("report", END)

    config: RunnableConfig = {
        "configurable": {"thread_id": run_id},
        # A safety net only: the attempt limit stops the loop first.
        "recursion_limit": 3 * len(tasks) * limits.max_attempts_per_task + 10,
    }
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, check_same_thread=False)
    try:
        app = graph.compile(checkpointer=SqliteSaver(connection))
        final = app.invoke(loop.start(), config)
    finally:
        connection.close()
    return RunReport.model_validate(final["report"])
