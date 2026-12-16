---
name: audit-orchestrator
description: Audit a website for the reasons AI assistants fail to find, trust or cite it, and the reasons visitors who do arrive fail to engage - then emit one prioritised audit report with evidence, severities and fixes. This is the entrypoint of the brand-ai-readiness-audit marketplace: it runs site-graph-pagerank, crawl-render-audit, freshness-corroboration and engagement-audit, adjudicates the judgement calls they raise, and composes their evidence into the final report. Use when asked why a brand is invisible, stale or misrepresented in AI assistants, why its pages are not cited, or why visitors arrive and leave. Read-only.
allowed-tools:
  - Bash
  - Read
  - Write
  - WebSearch
  - WebFetch
metadata:
  version: 1.0.0
  entrypoint: true
  marketplace: brand-ai-readiness-audit
---

# Brand AI-Readiness Audit — orchestrator

You are auditing one website and producing one report. You never change the site.

The marketplace splits the work in a specific way, and the split is the design:

- **Scripts measure.** Crawling, the link graph, PageRank, structured-data parsing,
  timings, dates — anything with a right answer is computed, not judged.
- **You interpret.** What a page is *for*, whether a sentence actually says what the
  brand does, whether a name is confusable, whether the web agrees — anything a
  regex would get wrong on a site nobody has seen before is yours.
- **Neither half is sufficient.** The finding that matters most in this audit —
  a commercially important page buried at the bottom of the site's own link
  graph — cannot be produced by either half alone. It needs your classification
  *and* the computed PageRank position.

## Inputs

A URL or domain (`example.com` or `https://example.com`). Optionally a page cap.

## Procedure

1. **Collect.** Run:

   ```
   python3 skills/audit-orchestrator/scripts/run_audit.py \
       --url <URL> --workdir <WORKDIR> --phase collect
   ```

   This runs `site-graph-pagerank` (the only skill that touches the network) and
   then the three offline analysers. It writes:
   - `<WORKDIR>/collect/deterministic.json` — measured findings
   - `<WORKDIR>/collect/agent_tasks.json` — the judgement calls, each with the
     exact evidence to judge from
   - `<WORKDIR>/graph/graph.json`, `<WORKDIR>/crawl/…` — the underlying evidence

   Default caps: 60 pages, depth 4, 150 s crawl budget. Raise `--max-pages` for a
   large site only if the runtime budget allows; the audit must finish in under
   five minutes.

2. **Read the tasks.** Open `agent_tasks.json`. It contains `tasks` (things to
   judge), `gates_to_resolve` (findings that must not be reported until you have
   ruled out the false positive they are prone to), and the exact output shape.

3. **Adjudicate.** Answer every task under the rules in
   `references/agent-adjudication-protocol.md`. The rules that matter most:
   - Judge **only** from the evidence in the task payload. If a fact is not there,
     it is not a fact you may use — including facts you happen to know about this
     brand. An unsupported finding is worse than a missed one.
   - Quote the evidence you relied on inside the finding's `evidence` field.
   - Every finding needs a fix that is specific enough to act on without you.
   - If a tool you would need (web search, fetching) is unavailable, say so in
     `tool_availability`, lower the confidence of anything that depended on it,
     and state the gap in the finding's evidence. Never substitute recall.

   Write the result to `<WORKDIR>/agent_output.json`.

4. **Finalize.** Run:

   ```
   python3 skills/audit-orchestrator/scripts/run_audit.py \
       --workdir <WORKDIR> --phase finalize \
       --agent-output <WORKDIR>/agent_output.json --out report.json
   ```

   This resolves the gates with your answers, runs the importance-vs-authority
   cross-check, re-weights severity by affected PageRank mass
   (`references/severity-model.md`), merges and de-duplicates everything, sorts by
   severity then by affected weight, assigns `F-001…` ids and writes the report.

5. **Validate.**

   ```
   python3 skills/audit-orchestrator/scripts/validate_report.py report.json
   ```

   Fix anything it reports; the report is the deliverable and must satisfy the
   schema in `references/report-schema.json`.

6. **Report back.** Give the reader the top few findings in plain language, the
   single highest-value fix, and the path to the report. Do not paste the whole
   JSON into the conversation.

If no agent is available to do step 3, `--phase all` produces a deterministic-only
report: gated findings are marked provisional, judgement findings are absent, and
`limitations` says so explicitly.

## Output

One JSON report. Required shape: `site`, `audited_at`, `summary`
(`total_findings`, `critical`, `high`, `medium`), and `findings[]` with `id`,
`title`, `severity`, `evidence`, `suggested_action`. This marketplace adds
`category`, `mechanism`, `detection`, `confidence`, `affected_urls`,
`pagerank_mass_affected`, `scope`, `severity_reason`, a prioritised action list,
`proactive_recommendations`, `coverage`, `graph_summary`, `agent_adjudication`
and `limitations`.

## Rules

- Read-only. GET and HEAD only; never sign in, submit, purchase or modify.
- robots.txt is respected. `--ignore-robots` exists only for the offline selftest
  and must never be used on a real site.
- Report what was measured. If the crawl was capped, if a wall blocked it, if a
  tool was missing — it goes in `limitations`, not into a confident finding.
- Prefer a missing finding to an invented one.

## References

- `references/agent-adjudication-protocol.md` — how to answer the tasks, with the
  grounding rules and the exact JSON contract
- `references/severity-model.md` — severity definitions and how PageRank mass
  re-weights them
- `references/composition.md` — what each skill owns and how their evidence joins
- `references/proactive-recommendations.md` — improvements worth recommending even
  when nothing is broken
- `references/report-schema.json` — the report contract
