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
from app.agents.investigator import TEST_PATH
from app.agents.planner import Planner
from app.domain.disturbance import SuiteResults, find_disturbances
from app.domain.run import RunLimits, RunReport, Task
from app.domain.stuck import (
    ADVICE,
    REPLAN_LEVEL,
    SPLIT_LEVEL,
    Ladder,
    error_signature,
    record_failure,
)
from app.memory.audit import AuditLog
from app.sandbox.docker import SandboxError
from app.tools.checks import Runner, run_check
from app.tools.git import Checkpoints, GitError
from app.tools.test_report import read_report, remove_report

ACTOR = "loop"


class State(TypedDict):
    tasks: list[dict[str, Any]]  # can change when a stuck task is split
    ladder: dict[str, Any]  # task id -> how stuck it is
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
        planner: Planner | None,
        step_prefix: str,
        calls_used: int,
    ) -> None:
        self.diagnoser = diagnoser
        self.planner = planner
        self.step_prefix = step_prefix
        self.calls_used = calls_used
        # With a planner, a stuck task climbs five levels before the run stops.
        self.attempt_cap = limits.max_attempts_per_task * (
            1 if planner is None else REPLAN_LEVEL + 1
        )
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
        tasks = {task.id: task for task in self._tasks(state)}
        for entry in reversed(state["history"]):
            if tasks[entry["task"]].check == check:
                return _load(entry["results"])
        return _load(state["baseline"][check])

    def _tasks(self, state: State) -> tuple[Task, ...]:
        return tuple(Task.model_validate(task) for task in state["tasks"])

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
            for t in self._tasks(state)
            if t.id not in done and set(done).issuperset(t.depends_on)
        )
        attempts = state["attempts"].get(task.id, 0)
        if attempts >= self.attempt_cap:
            return {"stop_reason": f"attempt limit reached on task {task.id}"}
        if state["model_calls"] >= self.limits.max_model_calls:
            return {"stop_reason": "model call limit reached"}

        failures = state["failures"].get(task.id, [])
        prompt = (
            f"Task: {task.description}\nCheck command: {task.check}\n"
            f"Earlier failures: {failures}"
        )
        level = Ladder.model_validate(state["ladder"].get(task.id, {})).level
        if level in ADVICE:
            prompt += f"\nAdvice: {ADVICE[level]}"
        before = self.checkpoints.fingerprint() if self.planner else ""
        tree = ""
        self.last_output = ""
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
            if self.planner:
                tree = self.checkpoints.fingerprint()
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
        elif attempts + 1 < self.attempt_cap:
            split = False
            if self.planner:
                split = self._escalate(
                    state,
                    task,
                    update,
                    signature=error_signature(problems, self.last_output),
                    tree=tree,
                    unchanged=tree == before,
                    repeated=built.repeated,
                )
            if not split and not update.get("stop_reason"):
                self._diagnose(state, task, [*problems, *feedback], update)
        return update

    def _escalate(
        self,
        state: State,
        task: Task,
        update: Update,
        *,
        signature: str,
        tree: str,
        unchanged: bool,
        repeated: bool,
    ) -> bool:
        """Move a stuck task up a level. Return True if it was split."""
        old = Ladder.model_validate(state["ladder"].get(task.id, {}))
        ladder, reason = record_failure(
            old,
            signature=signature,
            tree=tree,
            unchanged=unchanged,
            repeated_action=repeated,
            max_attempts=self.limits.max_attempts_per_task,
        )
        update["ladder"] = {**state["ladder"], task.id: ladder.model_dump(mode="json")}
        if not reason:
            return False
        if ladder.level > REPLAN_LEVEL:
            update["stop_reason"] = f"stuck on task {task.id} after all four levels"
            return False
        note = f"task {task.id} is stuck ({reason}): level {ladder.level}"
        self.audit.record(ACTOR, "stuck", note)
        update["evidence"] = [*update["evidence"], note]
        try:
            if ladder.level == SPLIT_LEVEL:
                return self._split(state, task, update)
            if ladder.level == REPLAN_LEVEL:
                self._replan(state, task, update)
        except SandboxError as error:
            self.checkpoints.rollback(self._head(state))
            update["stop_reason"] = f"Docker problem: {error}"
        return False

    def _planning_prompt(self, task: Task, update: Update) -> str:
        return (
            f"Task {task.id}: {task.description}\nCheck command: {task.check}\n"
            f"Failures: {update['failures'][task.id]}"
        )

    def _split(self, state: State, task: Task, update: Update) -> bool:
        """Code decides whether the proposed steps are usable."""
        left = self.limits.max_model_calls - update["model_calls"]
        if self.planner is None or left <= 0 or "." in task.id:
            return False
        found = self.planner.split(self._planning_prompt(task, update), left)
        head = self._head(state)
        self.checkpoints.rollback(head)
        update["model_calls"] += found.run.model_calls
        if found.run.fatal:
            update["stop_reason"] = found.run.error
            return False

        count = len(found.descriptions)
        root = self.checkpoints.work_tree
        usable = 2 <= count <= 4 and len(found.test_files) == count - 1
        usable = usable and all(
            TEST_PATH.fullmatch(path) and (root / path).is_file()
            for path in found.test_files
        )
        baseline = dict(state["baseline"])
        checks: list[str] = []
        for path in found.test_files if usable else ():
            check = f"{self.step_prefix}pytest -q {path}"
            status, results = self._run(check)
            self.checkpoints.rollback(head)
            # A step whose test already passes would prove nothing.
            usable = usable and status == "failed"
            baseline[check] = _dump(results)
            checks.append(check)
        if not usable:
            update["evidence"].append(f"task {task.id} could not be split")
            return False

        steps: list[Task] = []
        depends_on = task.depends_on
        for number, check in enumerate(checks, start=1):
            step = Task(
                id=f"{task.id}.{number}",
                description=(
                    f"{found.descriptions[number - 1]}\n(Part of: {task.description})"
                ),
                check=check,
                depends_on=depends_on,
            )
            steps.append(step)
            depends_on = (step.id,)
        # The last step keeps the id and the approved check of the whole task.
        steps.append(
            task.model_copy(
                update={
                    "description": (
                        f"{task.description}\nFinal step: {found.descriptions[-1]}"
                    ),
                    "depends_on": depends_on,
                }
            )
        )
        tasks: list[Task] = []
        for current in self._tasks(state):
            tasks += steps if current.id == task.id else [current]
        update["tasks"] = [item.model_dump(mode="json") for item in tasks]
        update["baseline"] = baseline
        self.audit.record(ACTOR, "split", f"task {task.id} into {count} steps")
        return True

    def _replan(self, state: State, task: Task, update: Update) -> None:
        left = self.limits.max_model_calls - update["model_calls"]
        if self.planner is None or left <= 0:
            return
        done = self._done(state)
        found = self.planner.replan(
            f"{self._planning_prompt(task, update)}\nFinished tasks: {done}", left
        )
        self.checkpoints.rollback(self._head(state))
        update["model_calls"] += found.run.model_calls
        if found.run.fatal:
            update["stop_reason"] = found.run.error
            return
        if not found.plan:
            return
        revised = task.model_copy(
            update={
                "description": (
                    f"{task.description}\nNew plan: {found.plan} "
                    f"(doubted choice: {found.questioned})"
                )
            }
        )
        update["tasks"] = [
            revised.model_dump(mode="json") if item["id"] == task.id else item
            for item in state["tasks"]
        ]
        self.audit.record(ACTOR, "replan", f"{found.questioned}: {found.plan}")
        if found.redo_task in done:
            index = done.index(found.redo_task)
            history = state["history"][:index]
            checkpoint = history[-1]["checkpoint"] if history else state["base"]
            self.checkpoints.rollback(checkpoint)
            update["history"] = history
            update["evidence"].append(f"task {found.redo_task} will be redone")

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
        ideas = [i for i in update["hypotheses"] if i["task_id"] == task.id]
        tried = [str(idea["approach"]) for idea in ideas]
        ladder = update.get("ladder", state["ladder"]).get(task.id, {})
        level = Ladder.model_validate(ladder).level
        causes = [str(idea["claim"]) for idea in ideas] if level >= 2 else []
        found = self.diagnoser.diagnose(
            task.id,
            f"Task: {task.description}\nCheck command: {task.check}\n"
            f"Why the attempt failed: {problems}\n{ADVICE.get(level, '')}",
            tried,
            left,
            causes=causes,
        )
        # Replanning may have gone back, so use the newest history.
        history = update.get("history", state["history"])
        head = history[-1]["checkpoint"] if history else state["base"]
        self.checkpoints.rollback(head)  # keeps nothing the Diagnoser ran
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
        for check in dict.fromkeys(task.check for task in self._tasks(state)):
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
        tasks = {task.id: task for task in self._tasks(state)}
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
        not_done = [task.id for task in self._tasks(state) if task.id not in done]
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
        return "build" if len(state["history"]) < len(state["tasks"]) else "verify"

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
            tasks=[task.model_dump(mode="json") for task in self.tasks],
            ladder={},
            base=base,
            baseline=baseline,
            history=[],
            attempts={},
            failures={},
            hypotheses=[],
            evidence=[],
            model_calls=self.calls_used,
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
    planner: Planner | None = None,
    step_prefix: str = "",
    calls_used: int = 0,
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
        diagnoser, planner, step_prefix, calls_used,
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
        # Splitting can turn one task into four.
        "recursion_limit": 12 * len(tasks) * loop.attempt_cap + 20,
    }
    database.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(database, check_same_thread=False)
    try:
        app = graph.compile(checkpointer=SqliteSaver(connection))
        final = app.invoke(loop.start(), config)
    finally:
        connection.close()
    return RunReport.model_validate(final["report"])
