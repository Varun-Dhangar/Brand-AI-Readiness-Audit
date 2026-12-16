# LangChain / LangGraph adapter (optional)

This directory is **not part of the marketplace**. No skill imports it, no skill
depends on it, `marketplace.json` does not mention it, and deleting the whole
directory changes nothing about the submission. `tests/selftest.py` asserts that,
by parsing every script under `skills/` and failing if any of them imports
anything outside the standard library.

## What it is

A second, independent consumer of the marketplace's agent contract.

When a host agent runs this marketplace, the orchestrator hands it
`collect/agent_tasks.json` and expects `agent_output.json` back. This adapter
fulfils that same contract with a LangChain program instead of a host agent — so
the audit can run headlessly, from a terminal or CI, with no agent harness at all.

That is the point of shipping it: it demonstrates that the interface between the
deterministic half and the judgement half is a **real, provider-neutral
contract**, not an assumption baked into one runtime. Two independent
implementations satisfy it and produce the same report format.

```
python3 adapters/langchain/run.py --url example.com --out report.json \
    --model anthropic:claude-sonnet-4-20250514

python3 adapters/langchain/run.py --url example.com --out report.json --model stub
python3 adapters/langchain/test_adapter.py        # offline, no key needed
```

Install: `pip install -r adapters/langchain/requirements.txt`

## The pipeline

```
collect ──► classify + review ──► assemble ──► finalize ──► validate
   │            (LangChain)                        ▲
   └───────── no tasks ─────────────────────────────┘
```

| node | who does the work |
|---|---|
| `collect` | the marketplace: crawl, link graph, PageRank, three analysers |
| `classify` / `review` | LangChain: one call for page types, then the review tasks, concurrently |
| `assemble` | write `agent_output.json` against the Pydantic schemas |
| `finalize` | the marketplace: gate resolution, the importance-vs-authority join, severity weighting, merge, report |
| `validate` | the marketplace's own validator |

The conditional edge is why this is a graph and not four function calls: a site
that returns nothing crawlable produces no review tasks, and the run must skip to
`finalize` and emit a report explaining why rather than waiting on an LLM to
adjudicate an empty payload.

`--no-graph` runs the identical nodes sequentially without `langgraph`, so
langgraph is optional inside the optional.

## Design decisions worth knowing

**The rules live in the marketplace, not in this code.** The system prompt is read
at run time from
`skills/audit-orchestrator/references/agent-adjudication-protocol.md` — the same
document a host agent follows. There is exactly one copy of the adjudication
rules, and editing it changes both paths. No prompt in this directory restates
them.

**The adapter cannot weaken the report.** It does not decide what gets in.
`agent_output.json` goes back through the orchestrator's finalize phase, which
still rejects findings that cite uncrawled URLs, that carry no evidence, or that
propose no action, and still records every rejection in
`agent_adjudication.agent_findings_rejected`. The stub model emits one
deliberately ungrounded finding on every run for exactly this reason, and the test
asserts it is rejected and never reaches the report.

**Structured output without provider lock-in.** `with_structured_output` is used
where the provider supports it; otherwise a `PydanticOutputParser` with one repair
retry — which is what lets the whole pipeline run against a local stub with no
tool-calling support.

**The task cap samples across skills.** `--max-tasks` bounds cost and latency.
Truncating the task list looks harmless and is not: tasks arrive grouped by skill,
so a cap of 14 over 10 discoverability + 4 trust + 11 engagement tasks silently
drops *every* engagement task and quietly turns the audit into half an audit. The
adapter round-robins by skill before truncating.

## `--model stub`

A deterministic, keyless chat model that answers from crude rules over the prompt.
It exists so the pipeline can be verified end to end with no credentials — the
adapter's test uses it — and so anyone can see the wiring work before spending a
token.

It is **not an audit**. It classifies pages by URL pattern, which is exactly what
the protocol forbids a real adjudicator from doing; it confirms no gates, so gated
findings stay provisional; and it emits one intentionally ungrounded finding as a
safety probe. Every real run uses `--model anthropic:…` or `--model openai:…`.

## Cost and latency

One call for page types plus up to `--max-tasks` review calls (default 14,
concurrency 4). On the fixture site that is ~15 calls with payloads of a few
thousand tokens each. The crawl itself stays inside the marketplace's own budget;
the LLM calls are what determine whether a run fits in five minutes, which is why
the cap exists and why it defaults low.

## Why this is an adapter and not the main path

The marketplace is submitted as Agent Skills, and Agent Skills are executed by an
agent that is already a language model. Putting LangChain in the required path
would mean a second LLM inside the first one's tool call, plus a hard dependency
tree, plus an API key, plus non-determinism — against a rubric that asks for
portable, self-contained, deterministic skills. The right place for a framework
here is beside the marketplace, for the case the marketplace cannot serve on its
own: running with no agent present.
