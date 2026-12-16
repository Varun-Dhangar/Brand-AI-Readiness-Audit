"""
The LangChain half of the adapter: turn `collect/agent_tasks.json` into
`agent_output.json` using an LLM, under the marketplace's own rules.

Two things are deliberate here.

1. **The rules are not written in this file.** The system prompt is read from
   `skills/audit-orchestrator/references/agent-adjudication-protocol.md` at run
   time. That document is what a host agent follows when it does this job itself,
   so the adapter and the host agent are held to exactly one set of rules, and a
   change to the protocol reaches both without anyone remembering to edit Python.

2. **Structured output without provider lock-in.** `with_structured_output` is
   used when the model supports it, and a plain Pydantic parser with a
   repair retry is used when it does not. That keeps the adapter working across
   providers and against a local stub model, which is the same portability
   requirement the skills themselves are held to.
"""
import json
import os
import re
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_core.output_parsers import PydanticOutputParser

from schemas import AgentOutput, PageTypeAnswer, ReviewAnswer

PROTOCOL_PATH = os.path.join(
    "skills", "audit-orchestrator", "references", "agent-adjudication-protocol.md"
)

GROUNDING_REMINDER = """
You are adjudicating one task of a website audit.

Absolute rules, restated because they matter more than anything else here:
- Judge ONLY from the evidence in the task payload below.
- Never use anything you happen to know about this brand. Your impression of it
  is the thing under audit; using it as evidence would make the audit circular.
- If the payload does not show something, the answer is that the evidence does
  not show it. A missing finding is better than an invented one.
- Quote the payload text you relied on inside each finding's `evidence`.
- `affected_urls` may contain only URLs that appear in the payload.
- Every finding needs an action specific enough to act on without asking you a
  follow-up question.

Return ONLY JSON matching the schema. No prose, no markdown fences.
"""


# --------------------------------------------------------------------------
# model construction
# --------------------------------------------------------------------------
def build_llm(spec: str, temperature: float = 0.0):
    """
    spec is "<provider>:<model>", e.g.:
        anthropic:claude-sonnet-4-20250514
        openai:gpt-4o-mini
        stub                      (no network, no key - wiring check only)
    """
    if spec == "stub":
        from stub_model import StubChatModel
        return StubChatModel()

    if ":" not in spec:
        raise SystemExit(
            "--model must be '<provider>:<model>' or 'stub' (got %r)" % spec)
    provider, model = spec.split(":", 1)

    if provider == "anthropic":
        try:
            from langchain_anthropic import ChatAnthropic
        except ImportError:
            raise SystemExit("pip install langchain-anthropic")
        if not os.environ.get("ANTHROPIC_API_KEY"):
            raise SystemExit("ANTHROPIC_API_KEY is not set")
        return ChatAnthropic(model=model, temperature=temperature, max_tokens=4096)

    if provider == "openai":
        try:
            from langchain_openai import ChatOpenAI
        except ImportError:
            raise SystemExit("pip install langchain-openai")
        if not os.environ.get("OPENAI_API_KEY"):
            raise SystemExit("OPENAI_API_KEY is not set")
        return ChatOpenAI(model=model, temperature=temperature)

    raise SystemExit("unknown provider %r (expected anthropic, openai or stub)"
                     % provider)


def load_protocol(marketplace_root: str) -> str:
    path = os.path.join(marketplace_root, PROTOCOL_PATH)
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        # The adapter must not be the reason a run fails. Degrade to the inline
        # reminder and say so.
        return "(adjudication protocol file not found at %s)" % path


# --------------------------------------------------------------------------
# structured invocation
# --------------------------------------------------------------------------
_JSON_BLOCK = re.compile(r"\{.*\}", re.S)


def _extract_json(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```[a-zA-Z]*\n?", "", text)
        text = re.sub(r"\n?```$", "", text).strip()
    m = _JSON_BLOCK.search(text)
    return m.group(0) if m else text


def invoke_structured(llm, schema, system: str, user: str, retries: int = 1):
    """
    Ask for `schema`. Prefer the provider's native structured output; fall back to
    a Pydantic parser over raw text, with one repair attempt that shows the model
    its own parse error.
    """
    native_error: Optional[Exception] = None
    if hasattr(llm, "with_structured_output"):
        try:
            return llm.with_structured_output(schema).invoke(
                [SystemMessage(content=system), HumanMessage(content=user)]
            ), None
        except Exception as exc:
            # The provider may not support tool-calling (stub models, some local
            # runtimes) or may have failed for a real reason. Either way, try the
            # text path; if that also fails, both errors are reported.
            native_error = exc

    parser = PydanticOutputParser(pydantic_object=schema)
    prompt = "%s\n\nSchema:\n%s" % (user, parser.get_format_instructions())
    last_error = native_error
    for attempt in range(retries + 1):
        raw = llm.invoke(
            [SystemMessage(content=system), HumanMessage(content=prompt)]
        )
        text = getattr(raw, "content", raw)
        if isinstance(text, list):  # some providers return content blocks
            text = "".join(b.get("text", "") for b in text if isinstance(b, dict))
        try:
            return parser.parse(_extract_json(text)), None
        except Exception as exc:
            last_error = exc
            prompt = (
                "%s\n\nYour previous answer did not parse:\n%s\n\nReturn ONLY "
                "valid JSON for the schema above." % (user, str(exc)[:400])
            )
    return None, last_error


# --------------------------------------------------------------------------
# task rendering
# --------------------------------------------------------------------------
def render_task(task: Dict[str, Any], gates: List[Dict[str, Any]]) -> str:
    parts = [
        "TASK TYPE: %s" % task.get("type"),
        "TASK ID: %s" % task.get("task_id"),
        "",
        "INSTRUCTION:",
        task.get("instruction", ""),
    ]
    if task.get("url"):
        parts += ["", "URL: %s" % task["url"]]
    if task.get("requires_tool"):
        parts += ["", "TOOL NOTE: this task would use %s. You do not have it in "
                  "this run: follow the protocol's no-tool branch rather than "
                  "answering from recall." % task["requires_tool"]]
    emit = task.get("emit") or {}
    if emit:
        parts += ["", "IF YOU RAISE A FINDING, IT SHOULD LOOK LIKE:",
                  json.dumps(emit, indent=2)]
    relevant = [g for g in gates
                if g.get("skill") == (task.get("task_id") or "").split(":")[0]]
    if relevant:
        parts += ["", "GATES YOU MAY RESOLVE IN THIS TASK (return them in "
                  "gate_decisions, keyed by finding_key):",
                  json.dumps(relevant, indent=2)[:4000],
                  "GATE KEYS YOU MAY RETURN: %s"
                  % ", ".join(g["finding_key"] for g in relevant)]
    parts += ["", "EVIDENCE PAYLOAD:",
              json.dumps(task.get("payload", {}), indent=2)[:14000]]
    return "\n".join(parts)


def render_gate_task(gates: List[Dict[str, Any]]) -> str:
    return "\n".join([
        "TASK TYPE: gate_resolution",
        "",
        "INSTRUCTION:",
        "Each entry below is a finding the deterministic checks declined to "
        "assert on their own, because it is prone to a specific false positive. "
        "For each, answer the question in its `gate.requires_agent_confirmation` "
        "from the finding's own evidence. Confirm only when the evidence supports "
        "it. Rejecting a false positive is as valuable as confirming a real "
        "finding. Return gate_decisions keyed by finding_key, with a short note "
        "saying what in the evidence decided it. Raise no new findings here.",
        "",
        "GATES:",
        json.dumps(gates, indent=2)[:14000],
        "",
        "GATE KEYS YOU MAY RETURN: %s"
        % ", ".join(g["finding_key"] for g in gates),
    ])


# --------------------------------------------------------------------------
# adjudication
# --------------------------------------------------------------------------
def _skill_of(task: Dict[str, Any]) -> str:
    return (task.get("task_id") or "unknown").split(":")[0]


def _interleave_by_skill(tasks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Round-robin across the skills that raised the tasks, preserving each
    skill's own ordering, so any cap takes a slice of the whole audit rather
    than all of one skill and none of another."""
    buckets: Dict[str, List[Dict[str, Any]]] = {}
    for t in tasks:
        buckets.setdefault(_skill_of(t), []).append(t)
    order, out = sorted(buckets), []
    while any(buckets[s] for s in order):
        for s in order:
            if buckets[s]:
                out.append(buckets[s].pop(0))
    return out



def adjudicate(
    tasks_doc: Dict[str, Any],
    llm,
    protocol: str,
    max_tasks: int = 14,
    concurrency: int = 4,
    on_event=None,
) -> Tuple[AgentOutput, List[str]]:
    """Run every task through the model and assemble one AgentOutput."""
    log: List[str] = []

    def emit(msg):
        log.append(msg)
        if on_event:
            on_event(msg)

    system = "%s\n\n%s" % (protocol, GROUNDING_REMINDER)
    tasks = list(tasks_doc.get("tasks") or [])
    gates = list(tasks_doc.get("gates_to_resolve") or [])

    page_task = next(
        (t for t in tasks if t.get("type") == "page_type_classification"), None)
    review_tasks = [t for t in tasks if t is not page_task]

    # Page-type classification first: the orchestrator's gate escalation and the
    # importance-vs-authority cross-check both depend on it, so it is worth a
    # call of its own even when the budget is tight.
    out = AgentOutput(tool_availability={"web_search": False, "fetch": False})
    if page_task:
        answer, err = invoke_structured(
            llm, PageTypeAnswer, system, render_task(page_task, []))
        if err or answer is None:
            emit("page_type_classification failed to parse: %s" % err)
        else:
            out.page_types = answer.page_types
            emit("classified %d pages" % len(answer.page_types))

    # Reviews, capped and run concurrently. The cap is a cost and latency control.
    #
    # It interleaves by skill before truncating. Plain truncation looks harmless
    # and is not: the tasks arrive grouped by skill, so a cap of 14 over
    # 10 discoverability + 4 trust + 11 engagement tasks silently drops every
    # engagement task, and the audit quietly becomes half an audit.
    selected = _interleave_by_skill(review_tasks)[:max_tasks]
    if len(review_tasks) > len(selected):
        by_skill = {}
        for t in selected:
            by_skill[_skill_of(t)] = by_skill.get(_skill_of(t), 0) + 1
        emit("capped review tasks at %d of %d (--max-tasks), sampled across "
             "skills: %s" % (len(selected), len(review_tasks),
                             ", ".join("%s=%d" % kv for kv in sorted(by_skill.items()))))

    def run_one(task):
        answer, err = invoke_structured(
            llm, ReviewAnswer, system, render_task(task, gates))
        return task, answer, err

    results = []
    if selected:
        with ThreadPoolExecutor(max_workers=max(1, concurrency)) as pool:
            for task, answer, err in pool.map(run_one, selected):
                results.append((task, answer, err))

    # One dedicated pass over any gate the review tasks did not resolve.
    if gates:
        decided = {k for _, a, _ in results if a for k in a.gate_decisions}
        pending = [g for g in gates if g["finding_key"] not in decided]
        if pending:
            answer, err = invoke_structured(
                llm, ReviewAnswer, system, render_gate_task(pending))
            if err or answer is None:
                emit("gate resolution failed to parse: %s" % err)
            else:
                results.append(({"task_id": "adapter:gates"}, answer, None))

    seen_finding_keys = set()
    for task, answer, err in results:
        tid = task.get("task_id")
        if err or answer is None:
            emit("%s failed to parse: %s" % (tid, err))
            continue
        for f in answer.findings:
            if f.key in seen_finding_keys:
                continue
            seen_finding_keys.add(f.key)
            out.findings.append(f)
        for key, decision in answer.gate_decisions.items():
            out.gate_decisions.setdefault(key, decision)
        for p in answer.proactive:
            if p.key not in {x.key for x in out.proactive}:
                out.proactive.append(p)
        emit("%s: %d finding(s), %d gate decision(s)"
             % (tid, len(answer.findings), len(answer.gate_decisions)))

    return out, log


def write_agent_output(out: AgentOutput, path: str) -> str:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out.model_dump(mode="json"), fh, indent=2, ensure_ascii=False)
    return path
