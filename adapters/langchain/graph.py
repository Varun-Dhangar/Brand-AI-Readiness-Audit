"""
The LangGraph half of the adapter: the audit as an explicit state machine.

    collect ──► classify+review ──► assemble ──► finalize ──► validate
       │                                            ▲
       └────────── (no tasks) ──────────────────────┘

The conditional edge is the point of using a graph here rather than four function
calls: a site that returns nothing crawlable produces no review tasks, and the run
must skip straight to finalize and emit a report that says why - not sit waiting
for an LLM to adjudicate an empty payload.

`build_pipeline()` returns something with `.invoke(state)` either way: a compiled
LangGraph when langgraph is installed, and an equivalent sequential runner when it
is not. The adapter is optional; langgraph is optional inside the optional.
"""
import json
import os
import subprocess
import sys
from typing import Any, Dict, List, Optional

from adjudicator import adjudicate, load_protocol, write_agent_output

try:
    from typing import TypedDict
except ImportError:  # py3.7
    from typing_extensions import TypedDict


class AuditState(TypedDict, total=False):
    # inputs
    url: str
    workdir: str
    out: str
    marketplace_root: str
    llm: Any
    max_pages: int
    max_tasks: int
    concurrency: int
    crawl_budget_seconds: float
    # flowing state
    tasks: Dict[str, Any]
    task_count: int
    agent_output_path: Optional[str]
    report: Dict[str, Any]
    valid: bool
    log: List[str]


def _script(root: str, *parts: str) -> str:
    return os.path.join(root, "skills", *parts)


def _run(cmd: List[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def _log(state: AuditState, msg: str) -> List[str]:
    log = list(state.get("log") or [])
    log.append(msg)
    print("  %s" % msg, flush=True)
    return log


# --------------------------------------------------------------------------
# nodes
# --------------------------------------------------------------------------
def node_collect(state: AuditState) -> AuditState:
    """Deterministic evidence: crawl, graph, PageRank, the three analysers."""
    root = state["marketplace_root"]
    cmd = [
        sys.executable, _script(root, "audit-orchestrator", "scripts", "run_audit.py"),
        "--url", state["url"], "--workdir", state["workdir"], "--phase", "collect",
        "--max-pages", str(state.get("max_pages", 60)),
        "--crawl-budget-seconds", str(state.get("crawl_budget_seconds", 150)),
    ]
    proc = _run(cmd, timeout=state.get("crawl_budget_seconds", 150) + 120)
    if proc.returncode != 0:
        raise RuntimeError("collect failed:\n%s" % proc.stderr[-2000:])
    tasks_path = os.path.join(state["workdir"], "collect", "agent_tasks.json")
    with open(tasks_path, encoding="utf-8") as fh:
        tasks = json.load(fh)
    n = len(tasks.get("tasks") or [])
    return {
        **state,
        "tasks": tasks,
        "task_count": n,
        "log": _log(state, "collect: %d review task(s), %d gate(s)"
                    % (n, len(tasks.get("gates_to_resolve") or []))),
    }


def node_adjudicate(state: AuditState) -> AuditState:
    """The LLM half, under skills/audit-orchestrator/references/agent-adjudication-protocol.md."""
    protocol = load_protocol(state["marketplace_root"])
    log = list(state.get("log") or [])
    out, events = adjudicate(
        state["tasks"],
        state["llm"],
        protocol,
        max_tasks=state.get("max_tasks", 14),
        concurrency=state.get("concurrency", 4),
        on_event=lambda m: print("  %s" % m, flush=True),
    )
    path = os.path.join(state["workdir"], "agent_output.json")
    write_agent_output(out, path)
    log += events
    log.append("adjudicate: %d page type(s), %d finding(s), %d gate decision(s)"
               % (len(out.page_types), len(out.findings), len(out.gate_decisions)))
    return {**state, "agent_output_path": path, "log": log}


def node_finalize(state: AuditState) -> AuditState:
    """Gate resolution, the importance-vs-authority join, severity weighting,
    merge, schema-validated report. All of it in the marketplace, none of it here."""
    root = state["marketplace_root"]
    cmd = [
        sys.executable, _script(root, "audit-orchestrator", "scripts", "run_audit.py"),
        "--workdir", state["workdir"], "--phase", "finalize", "--out", state["out"],
        "--max-pages", str(state.get("max_pages", 60)),
    ]
    if state.get("agent_output_path"):
        cmd += ["--agent-output", state["agent_output_path"]]
    proc = _run(cmd, timeout=180)
    if proc.returncode != 0:
        raise RuntimeError("finalize failed:\n%s" % proc.stderr[-2000:])
    with open(state["out"], encoding="utf-8") as fh:
        report = json.load(fh)
    s = report["summary"]
    return {
        **state,
        "report": report,
        "log": _log(state, "finalize: %d findings (%d critical, %d high, %d medium, "
                           "%d low)" % (s["total_findings"], s["critical"], s["high"],
                                        s["medium"], s.get("low", 0))),
    }


def node_validate(state: AuditState) -> AuditState:
    root = state["marketplace_root"]
    proc = _run([sys.executable,
                 _script(root, "audit-orchestrator", "scripts", "validate_report.py"),
                 state["out"]], timeout=60)
    ok = proc.returncode == 0
    return {**state, "valid": ok,
            "log": _log(state, "validate: %s" % (proc.stdout or proc.stderr).strip())}


def _has_tasks(state: AuditState) -> str:
    return "adjudicate" if state.get("task_count") else "finalize"


# --------------------------------------------------------------------------
# assembly
# --------------------------------------------------------------------------
def build_pipeline(use_graph: bool = True):
    if use_graph:
        try:
            from langgraph.graph import END, START, StateGraph
        except ImportError:
            use_graph = False

    if use_graph:
        g = StateGraph(AuditState)
        g.add_node("collect", node_collect)
        g.add_node("adjudicate", node_adjudicate)
        g.add_node("finalize", node_finalize)
        g.add_node("validate", node_validate)
        g.add_edge(START, "collect")
        g.add_conditional_edges("collect", _has_tasks,
                                {"adjudicate": "adjudicate", "finalize": "finalize"})
        g.add_edge("adjudicate", "finalize")
        g.add_edge("finalize", "validate")
        g.add_edge("validate", END)
        return g.compile()

    class Sequential:
        """Same nodes, same conditional edge, no langgraph."""

        def invoke(self, state):
            state = node_collect(state)
            if state.get("task_count"):
                state = node_adjudicate(state)
            state = node_finalize(state)
            return node_validate(state)

    return Sequential()
