# How the five skills compose

## The split

```
                    ┌──────────────────────────┐
                    │   site-graph-pagerank    │  the only network access
                    │  crawl → parse → graph   │  fetch each page once
                    │  PageRank · HITS · shape │  robots-aware, bounded
                    └────────────┬─────────────┘
                                 │  workdir: parsed pages + graph
             ┌───────────────────┼───────────────────┐
             ▼                   ▼                   ▼
   ┌──────────────────┐ ┌──────────────────┐ ┌──────────────────┐
   │ crawl-render-    │ │ freshness-       │ │ engagement-      │
   │ audit            │ │ corroboration    │ │ audit            │
   │ can a machine    │ │ is the fact here,│ │ can the arriving │
   │ reach/render/read│ │ current, and     │ │ visitor orient   │
   │ (A, B, C)        │ │ corroborated (D) │ │ and act (E)      │
   └────────┬─────────┘ └────────┬─────────┘ └────────┬─────────┘
            │  findings + review tasks + gates        │
            └───────────────────┬─────────────────────┘
                                ▼
                    ┌──────────────────────────┐
                    │    audit-orchestrator    │  ENTRYPOINT
                    │  adjudicate · cross-check│
                    │  weight · merge · report │
                    └──────────────────────────┘
```

## Why these boundaries and not others

**Network access is one skill's job.** Every page is fetched exactly once, the
whole marketplace's network behaviour can be audited by reading one file, and the
other three skills are pure functions over stored evidence — so they are
deterministic, instantly re-runnable, and testable offline with no server at all.
That property is what makes the regression suite in `tests/` possible.

**The graph is a substrate, not a check.** It was tempting to leave the crawl inside
the discoverability skill, as the handout's example layout does. But three
different skills need PageRank for three different reasons — budget allocation,
severity weighting, and orientation modelling — and the orchestrator needs it for a
fourth. A shared substrate that three consumers genuinely read is separation of
concerns; the same code duplicated per skill, or hidden inside one of them, is not.

**The three consumers are split by mechanism, not by convenience.** Each owns one
of the appendix's failure families and nothing else, so a finding has exactly one
home. `sameAs` is checked only in `freshness-corroboration` (it is an identity
signal) even though `crawl-render-audit` parses the same JSON-LD blocks; broken
links are checked only in `engagement-audit` even though the crawler saw the status
codes. Every time two skills could plausibly own a check, one was picked and the
reason recorded.

**The orchestrator is not a shell script.** Composition is where three things
happen that no consumer skill can do alone: resolving the gates with the agent's
judgement, joining semantic importance to structural authority, and weighting
severity by the share of the site affected.

## The join that needs both halves

The finding `buried-high-value-pages` exists only in the orchestrator, because it
is the product of two things neither half can produce alone:

- **What a page is for** — pricing, product, contact — is a semantic judgement over
  content. A URL-pattern rule gets it wrong on the first unseen site. Only the
  language model can do it.
- **Where the site's own links actually put that page** — PageRank percentile,
  content in-degree, hops from the homepage — is a computation over a graph. A
  language model asked to eyeball it over hundreds of nodes would be
  non-deterministic and wrong. Only the script can do it.

Put them together and you get: *"your pricing page is what customers need, and your
own site links to it only from the footer, 3 clicks deep, at PageRank percentile
0.18."* That is specific, falsifiable, and actionable — and it is invisible to a
checklist auditor and to a language model reading pages one at a time.

The same shape appears in the gates: the scripts measure a condition and decline to
call it a defect until the agent has ruled out the case where it isn't one.

## Running a skill on its own

Each consumer skill is independently useful given a workdir:

```
python3 skills/site-graph-pagerank/scripts/build_graph.py --url <URL> --workdir W
python3 skills/engagement-audit/scripts/audit.py --workdir W --out engagement.json
```

The orchestrator is the entrypoint because composition is where the value is, but
nothing in the design forces all-or-nothing use.
