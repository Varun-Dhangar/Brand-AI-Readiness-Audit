---
name: site-graph-pagerank
description: Crawl one website politely and bounded, build its internal link graph, compute PageRank (uniform, content-only and homepage-biased), HITS hub/authority scores and graph-shape metrics, and allocate the audit budget to the pages that carry the most weight. Produces the shared evidence substrate - a parsed page cache plus the graph - that the discoverability, trust and engagement audits all read. Use when an audit needs to know which pages of a site actually matter, which are buried, and which are unreachable. Read-only, robots-aware, standard library only.
allowed-tools:
  - Bash
  - Read
metadata:
  version: 1.0.0
  marketplace: brand-ai-readiness-audit
  network: outbound GET only, to the audited site
---

# Site link graph and PageRank

This is the only skill in the marketplace that touches the network. Everything
else reads what this skill writes. That is deliberate: it makes every page fetched
exactly once, keeps the audit inside its time budget, and makes the whole
marketplace's network behaviour auditable in one place.

## When to use

Run this first, before any other skill in the marketplace. Run it on its own when
you need to know a site's internal link structure — which pages hold the weight,
which are orphaned, how deep the content sits, whether the structure is a
hierarchy or a repeated menu.

## Why PageRank, specifically

A site's internal link graph is the path both a crawler and a reader must walk.
PageRank is the standard, deterministic way to score position in that graph, and
it answers three questions no per-page check can:

1. **Where should the audit spend its time?** Expensive checks run on the
   highest-PageRank pages first, because that is where crawler attention and human
   traffic concentrate. This is what keeps a bounded audit representative.
2. **Which pages are buried?** A page's PageRank position is its structural
   importance. Compared against what the page is *for* (the agent's judgement), a
   large gap is the "buried money page" finding — the audit's highest-value join.
3. **How much does a defect matter?** A render gap on pages holding 40% of the
   site's internal weight is a different problem from the same gap on one
   forgotten page. Affected PageRank mass is how severity gets weighted.

Details, variants and interpretation: `references/pagerank-method.md`.

## Inputs

- `--url` the site (with or without scheme)
- `--workdir` where the evidence goes
- caps: `--max-pages` (default 60), `--max-depth` (4), `--budget-seconds` (150),
  `--timeout` (8), `--concurrency` (4), `--delay` (0.05, overridden upward by any
  Crawl-delay in robots.txt)

## Procedure

1. Normalise the URL; derive the origin and the registrable domain (the crawl
   never leaves it).
2. Fetch `robots.txt`. Record, per known assistant/search user-agent, whether the
   site root may be fetched, plus any Crawl-delay and Sitemap lines. Obey these
   rules for the rest of the run.
3. Probe agent-facing surfaces once each: `/llms.txt`, `/llms-full.txt`,
   `/ai.txt`, `/sitemap.xml`, `/humans.txt`; a deliberately nonsensical URL
   (soft-404 detection); and the http / www origin variants (duplicate-origin
   detection).
4. Crawl breadth-first **from the homepage**, following internal links. Sitemap
   URLs are a fallback pool sampled across path sections, used only once
   link-following is exhausted — seeding from a large sitemap would fetch a set of
   unrelated leaf pages and produce a graph with no edges. See
   `references/crawl-policy.md`.
5. Parse each response with the standard library: title, meta, canonical,
   headings, visible text, links (marked boilerplate when inside nav/header/
   footer/aside), images, scripts, JSON-LD blocks, app-shell markers, dates.
   Error and challenge responses are parsed for evidence but kept out of the graph
   and their links are not followed.
6. Build the graph over successfully-fetched HTML pages. Compute:
   - `pagerank` — uniform teleport, damping 0.85, power iteration to 1e-10
   - `pagerank_content_only` — the same over body-content links only, excluding
     boilerplate; the gap exposes pages propped up purely by a repeated menu
   - `pagerank_home_biased` — teleport concentrated on the homepage; models the
     reader or crawler that lands there and follows links
   - `hub_score` / `authority_score` (HITS), `hops_from_home` (BFS),
     in/out degree with and without boilerplate
7. Compute graph-shape metrics: Gini and normalised entropy of the PageRank
   distribution, mass held by the top 3 pages, average out-degree, orphan, dead-end
   and boilerplate-only counts, the site-wide nav core, median response time.
8. Allocate the audit budget: the top `--top-k` pages by PageRank, plus one
   representative page from each otherwise-unrepresented URL section so the deep
   checks are not confined to one part of the site.
9. Write `crawl/index.json`, `crawl/pages/*.json`, `crawl/raw/*.html`,
   `graph/graph.json`.

```
python3 scripts/build_graph.py --url <URL> --workdir <WORKDIR> [--json]
```

## Output

The workdir contract that every other skill in this marketplace reads:

| path | contents |
|---|---|
| `crawl/index.json` | every URL requested, status, timing, headers, robots findings, well-known probes, caps, `crawl_truncated`, `link_discovery_exhausted` |
| `crawl/pages/<id>.json` | one parsed record per fetched HTML page |
| `crawl/raw/<id>.html` | the HTML as served, before any JavaScript |
| `graph/graph.json` | nodes with all scores, edge lists, orphan/dead-end/deep/boilerplate-only lists, metrics, budget |

Full field list: `references/evidence-contract.md`.

## Honesty rules

- If the crawl hit its page cap, `crawl_truncated` is true and orphan/unreachable
  lists are withheld — at that sample size, "nothing links here" cannot be
  distinguished from "the crawl stopped early".
- Dead ends are judged on the page's own internal links, not on how many of its
  targets happened to be inside the sample.
- If nothing was fetchable, a well-formed empty graph is written so the rest of
  the marketplace can still run and report why.

## Safety

Read-only: GET only, no forms, no authentication, no cookies carried between
hosts. Never leaves the registrable domain. Honours robots.txt for every request
including the well-known probes. Caps pages, depth, per-request time and total
wall-clock. Standard library only — `requests`, `networkx` and a headless browser
are used if present but never required.
