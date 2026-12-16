# brand-ai-readiness-audit

An Agent Skill Marketplace that audits any website for two complementary questions — **why AI assistants fail to find, trust and cite a brand**, and
**why the visitors who do arrive fail to engage** — and emits one prioritised
report of findings, evidence and fixes.

Read-only. It audits and recommends; no skill in it ever modifies a live site.

## Project at a glance

- **Goal:** identify obstacles to AI discoverability, machine-readable content, trust and visitor engagement; return evidence-backed recommendations rather than change a site.
- **Core techniques:** robots-aware crawling, internal link graph, PageRank, deterministic checks, optional LLM adjudication, schema validation.
- **Stack:** Python standard library; optional LangChain/LangGraph adapter.
- **See the output:** [synthetic example report](examples/sample-report.json) and [agent task contract](examples/sample-agent-tasks.json).
- **Try it offline:** `python3 tests/selftest.py` tests against a local synthetic website; no API credentials needed.

## Architecture at a glance

```mermaid
flowchart TD
    U["Caller — CLI / host agent / langchain adapter"] --> ORCH

    subgraph ORCH["audit-orchestrator (entrypoint)"]
        direction TB
        O1["1 . run site-graph-pagerank"]
        O2["2 . run the three analyser skills"]
        O3["3 . classify what each high-PageRank<br/>page is for"]
        O4["4 . hand agent_tasks.json to the agent"]
        O5["5 . finalize: resolve gates, cross-check<br/>importance vs authority, reweight severity,<br/>dedupe, validate"]
        O1 --> O2 --> O3 --> O4 --> O5
    end

    ORCH -.->|"bounded, robots-aware crawl"| SGP["site-graph-pagerank<br/><i>the only skill that fetches anything</i>"]
    SGP -->|"crawl/  graph/  (shared evidence)"| CRA["crawl-render-audit<br/>off-site: can a machine reach & read it"]
    SGP --> FC["freshness-corroboration<br/>off-site: is it current, corroborated, unambiguous"]
    SGP --> EA["engagement-audit<br/>on-site: can a visitor orient, reach, act"]

    CRA --> COLLECT[("collect/deterministic.json<br/>collect/agent_tasks.json")]
    FC --> COLLECT
    EA --> COLLECT

    COLLECT --> AGENT{{"Agent adjudication<br/>grounded — quote the evidence, never recall"}}
    AGENT -->|"agent_output.json"| O5
    O5 --> REPORT[("report.json")]
```

Two things this diagram is trying to make visually obvious:

1. **`site-graph-pagerank` is the only skill with network access.** The three
   analyser skills never fetch anything themselves — they all read the same
   crawl/graph evidence it wrote, which is what keeps the audit fast and the
   analysers' output deterministic and replayable.
2. **The agent sits strictly between `collect` and `finalize`.** It never talks to
   the analyser skills directly, and `finalize` re-validates everything it returns
   — an agent cannot weaken the report by asserting something ungrounded (see
   [Generalisation, and how it was tested](#generalisation-and-how-it-was-tested)).

## Quick start

Three ways to run it, depending on whether something is answering the judgement
calls:

| mode | when to use it | agent involved? |
|---|---|---|
| **A. Deterministic only** | fastest smoke test; only the checks that need no judgement | no |
| **B. Two-phase, agent-adjudicated** | the real, full-strength audit | yes — a host agent (or you, by hand) |
| **C. Headless via the LangChain adapter** | CI / no host agent available | yes — automated, via `adapters/langchain/` |

**A — deterministic only, one command:**

```bash
python3 skills/audit-orchestrator/scripts/run_audit.py \
    --url example.com --workdir ./_audit --phase all --out report.json

python3 skills/audit-orchestrator/scripts/validate_report.py report.json
```

**B — two-phase, agent adjudicates the judgement calls:**

```mermaid
sequenceDiagram
    participant You
    participant CLI as run_audit.py
    participant Agent as Host agent (you / Claude / etc.)
    participant Val as validate_report.py

    You->>CLI: --phase collect --url example.com --workdir ./_audit
    CLI-->>You: ./_audit/collect/agent_tasks.json
    You->>Agent: answer each task per skills/audit-orchestrator/SKILL.md<br/>(quote or cite the supplied evidence only)
    Agent-->>You: ./_audit/agent_output.json
    You->>CLI: --phase finalize --agent-output agent_output.json --out report.json
    CLI-->>You: report.json  (gates resolved, severity reweighted, deduped)
    You->>Val: validate_report.py report.json
    Val-->>You: VALID, or a list of schema/consistency errors
```

```bash
# phase 1 — collect evidence, emit the open judgement calls
python3 skills/audit-orchestrator/scripts/run_audit.py \
    --url example.com --workdir ./_audit --phase collect
#   → answer ./_audit/collect/agent_tasks.json per skills/audit-orchestrator/SKILL.md
#   → write ./_audit/agent_output.json

# phase 2 — finalize using those answers
python3 skills/audit-orchestrator/scripts/run_audit.py \
    --workdir ./_audit --phase finalize \
    --agent-output ./_audit/agent_output.json --out report.json

python3 skills/audit-orchestrator/scripts/validate_report.py report.json
```

**C — headless, no manual step** (see [below](#optional-running-it-without-an-agent-adapterslangchain)):

```bash
pip install -r adapters/langchain/requirements.txt
python3 adapters/langchain/run.py --url example.com --out report.json \
    --model anthropic:claude-sonnet-4-20250514
```

**Regression / sanity check, no network needed, any time:**

```bash
python3 tests/selftest.py
```

Python 3.8+. **Standard library only** — no install step, nothing to download.
`requests`, `beautifulsoup4`, `networkx`, `jsonschema` and a headless browser are
used automatically if they happen to be present, and are never required.

## The idea

A link-graph computation and a language model each solve half of this problem and
neither solves it alone.

- **PageRank over the site's own internal link graph** says where a page actually
  stands: what carries the site's weight, what is buried, what is unreachable. It
  is deterministic, cheap, falsifiable, and completely blind to meaning.
- **The agent running the skill** says what a page is *for*, whether a sentence
  really states what the brand does, whether a name is confusable — the judgements
  where a hardcoded rule overfits to whatever sites its author happened to look at.

So the scripts measure and the agent interprets, and the audit's most valuable
finding is the join of the two: *a page the agent classifies as commercially
important, sitting at the bottom of the distribution the script computed.* No
checklist finds it, and no language model reading pages one at a time finds it
either.

The same division suppresses false positives. Checks that would misfire on some
site shapes do not assert; they emit a **gate**, and the agent rules the false
positive in or out before the finding is allowed into the report. The clean-site
regression test below is what that buys.

## The five skills

| skill | owns | network |
|---|---|---|
| **audit-orchestrator** *(entrypoint)* | Sequences the others, adjudicates their judgement calls, joins importance to authority, weights severity, merges, validates, emits the report | via the agent's own tools only |
| **site-graph-pagerank** | Bounded robots-aware crawl → parsed page cache → internal link graph → PageRank (uniform, content-only, homepage-biased) + HITS + shape metrics → audit budget | **the only skill that fetches anything** |
| **crawl-render-audit** | Can a machine reach, render and read it: bot walls, robots and noindex/nosnippet, JS render gaps, structured data, titles/headings, facts locked in images, canonical and origin duplication, agent surfaces | none |
| **freshness-corroboration** | Is the fact here, is it current, does anything else say it, and is the entity unambiguous | none (hands off-site checks to the agent) |
| **engagement-audit** | Can the arriving visitor orient, reach what they came for, and act — using the link graph as the orientation model | none |

Detail on why these boundaries: `skills/audit-orchestrator/references/composition.md`.

### How the entrypoint composes them

1. Runs `site-graph-pagerank`, which writes the shared evidence: every parsed page,
   the link graph, three PageRank variants, graph-shape metrics, and a
   PageRank-ranked audit budget.
2. Runs the three analysers over that workdir. Each emits measured findings, plus
   `agent_review` tasks for what it cannot settle, plus `gate`s on the findings
   that would otherwise be false positives on some sites.
3. Adds the one judgement it owns itself, because more than one skill depends on
   it: **what each high-PageRank page is for**.
4. The agent answers the tasks under a strict grounding rule — judge only from the
   supplied evidence, quote what you relied on, never from recall.
5. Finalize resolves the gates, runs the importance-vs-authority cross-check,
   re-weights severity by affected PageRank mass, merges, de-duplicates, sorts,
   assigns ids, and validates against the report schema.

```mermaid
flowchart LR
    F1["deterministic findings<br/>(collect/deterministic.json)"] --> M["merge + dedupe"]
    F2["agent-adjudicated findings<br/>(agent_output.json)"] --> G{"gate?"}
    G -->|"agent confirmed"| M
    G -->|"agent rejected"| DROP["suppressed —<br/>recorded in findings_suppressed_by_gate"]
    M --> X["importance-vs-authority<br/>cross-check"]
    X --> W["severity reweighted by<br/>affected PageRank mass"]
    W --> V["validate against<br/>report-schema.json"]
    V --> R[("report.json")]
```

This is also where the false-positive suppression actually happens: a check that
would misfire on some site shapes never asserts a finding directly — it emits a
**gate**, and only an agent confirmation lets it through `finalize` into `M` above.
Nothing dropped here disappears silently — the report's `agent_adjudication` block
carries `findings_suppressed_by_gate` (a gate the agent rejected) and
`agent_findings_rejected` (an agent finding `finalize` itself threw out, e.g. for
being ungrounded) as detailed lists, so a reviewer can see exactly what was caught
and why.

## The report

Meets the required schema (`site`, `audited_at`, `summary` with counts by severity,
`findings[]` with `id`, `title`, `severity`, `evidence`, `suggested_action`) and
adds, per finding: `category`, `mechanism` (which appendix failure mode it traces
to), `detection` (`deterministic` / `agent` / `hybrid`), `confidence`,
`affected_urls`, `pagerank_mass_affected`, `scope` and `severity_reason` — plus a
prioritised action list, `proactive_recommendations`, `coverage`, `graph_summary`,
`agent_adjudication` (including what was rejected and what a gate suppressed) and
`limitations`.

Schema: `skills/audit-orchestrator/references/report-schema.json`.
Validator: `skills/audit-orchestrator/scripts/validate_report.py` (uses
`jsonschema` if installed, falls back to an equivalent built-in check, and also
verifies cross-field consistency a schema cannot express).

## Generalisation, and how it was tested

No example sites were provided, so the design rule was: **encode mechanisms, not
site shapes.** Every check traces to one of the appendix mechanisms, and any check
that needed to know a site's conventions was turned into an agent task instead of a
regex.

`tests/selftest.py` runs the whole marketplace against three site archetypes on a
local server, with no network access:

| archetype | expected | actual |
|---|---|---|
| a site with eleven planted defects | every one detected, ungrounded agent findings rejected, gate rejections suppressing findings | 23 findings, all planted defects found |
| a **well-built** site (schema + `sameAs`, current dates, real prose, viewport, canonical, contextual links, prices, contact) | **nothing** | **0 findings** |
| a site behind an anti-bot wall | the wall, and nothing invented from behind it | 1 finding: the wall |

The clean-site case is the important one. It is the false-positive test, and three
real precision bugs were found and fixed by it — `sameAs` targets not counting as
identity links, section indexes treated as undated articles, and a call-to-action
check that fired on pages which plainly had one.

Live runs during development surfaced two more failures that no synthetic fixture
would have: a large site's sitemap being alphabetical (which made a bounded crawl
fetch unrelated leaf pages and produce a graph with no edges — the crawl is now
breadth-first from the homepage, with the sitemap as a section-diversified fallback
pool), and error-response bodies being discarded (which hid a live site's anti-bot
challenge pages — they are now read, and detected).

## Optional: running it without an agent (`adapters/langchain/`)

The marketplace expects a host agent to answer the judgement tasks. It does not
require one. `adapters/langchain/` is a second, independent consumer of the same
`collect/agent_tasks.json` → `agent_output.json` contract, built on LangChain and
LangGraph, so the audit can run headlessly from a terminal or CI.

```bash
pip install -r adapters/langchain/requirements.txt
python3 adapters/langchain/run.py --url example.com --out report.json \
    --model anthropic:claude-sonnet-4-20250514

python3 adapters/langchain/run.py --url example.com --out report.json --model stub
python3 adapters/langchain/test_adapter.py    # offline, no API key required
```

It is strictly optional and strictly isolated: no skill imports it,
`marketplace.json` does not mention it, and deleting the directory changes
nothing. `tests/selftest.py` enforces that by AST-parsing every script under
`skills/` and failing if one imports anything outside the standard library.

The adapter also cannot weaken the report — its output goes back through the same
finalize phase, which still rejects ungrounded findings. Its stub model emits one
deliberately ungrounded finding on every run, and the adapter test asserts the
orchestrator rejects it.

Its real purpose is evidence: the interface between the deterministic half and the
judgement half is a genuine provider-neutral contract, not an assumption about one
runtime. Two independent implementations satisfy it and produce the same report.
Details, and why LangChain is beside the marketplace rather than inside it:
`adapters/langchain/README.md`.

## Safety and scope

- Read-only: GET/HEAD only; no authentication, no forms, no writes, nothing
  destructive.
- robots.txt is honoured for every request, `Crawl-delay` included. Bot protection
  is reported, never circumvented.
- Bounded: 60 pages, depth 4, 8 s per request, 150 s crawl budget, 4 concurrent
  requests, small inter-request delay. A 60-page live audit measured ~7 s
  end-to-end, well inside the 5-minute target.
- Never leaves the audited registrable domain.
- Portable: standard library only; the manifest is self-contained; no external
  service is needed to resolve it.
- `--ignore-robots` exists solely so the offline selftest can run against a local
  fixture server, and must never be used on a real site.

## Layout

```
brand-ai-readiness-audit/
  marketplace.json                 manifest: 5 skills, exactly one entrypoint
  README.md
  skills/
    audit-orchestrator/            ENTRYPOINT
      SKILL.md  scripts/{run_audit,validate_report}.py
      references/{agent-adjudication-protocol,severity-model,composition,
                  proactive-recommendations,report-schema.json}
    site-graph-pagerank/
      SKILL.md  scripts/build_graph.py
      references/{pagerank-method,crawl-policy,evidence-contract}.md
    crawl-render-audit/
      SKILL.md  scripts/audit.py
      references/{render-gap-signals,structured-data-requirements}.md
    freshness-corroboration/
      SKILL.md  scripts/audit.py
      references/{claim-and-entity-signals,corroboration-protocol}.md
    engagement-audit/
      SKILL.md  scripts/audit.py
      references/engagement-signals.md
  tests/
    selftest.py  make_fixture.py  fixture_server.py
  examples/
    sample-report.json  sample-agent-tasks.json
  adapters/langchain/              OPTIONAL - nothing above depends on it
    run.py  graph.py  adjudicator.py  schemas.py  stub_model.py
    test_adapter.py  requirements.txt  README.md
```
