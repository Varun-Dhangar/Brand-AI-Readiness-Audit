---
name: crawl-render-audit
description: Audit whether a machine can reach, render and read a website - anti-bot walls and blocked crawlers, robots.txt and noindex/nosnippet directives, JavaScript render gaps where content only exists after hydration, missing or invalid schema.org structured data, unreadable titles and headings, facts locked inside images, canonical and duplicate-origin problems, and missing agent-facing surfaces like sitemaps and llms.txt. Use when diagnosing why a brand is absent from AI assistant answers or search results despite having good content. Offline analyser over a site-graph-pagerank workdir; makes no network calls.
allowed-tools:
  - Bash
  - Read
metadata:
  version: 1.0.0
  marketplace: brand-ai-readiness-audit
  reads: site-graph-pagerank workdir
---

# Crawl and render audit (off-site discoverability)

Three things must succeed before a brand can be cited: a machine has to be **let
in**, it has to **see the content in the HTML it is served**, and it has to be able
to **lift a specific fact out**. This skill checks all three. If any one fails, the
page is invisible to that system no matter how good it looks in a browser.

## When to use

When a brand does not appear in AI assistant answers, is not cited as a source, or
appears without the details it publishes. Run after `site-graph-pagerank`.

## Inputs

`--workdir` — a workdir produced by `site-graph-pagerank`. Optional
`--thin-words` (default 120) sets the served-text threshold used by the render-gap
check.

## Procedure

1. **Reachability.** If nothing was fetchable, emit one critical finding saying so
   and stop: every other measurement would be about a response that is not the
   site.
2. **Anti-bot wall.** Detect challenge and block pages (interstitial phrasing, or
   403/429/503 with almost no text). If they are the majority, report the wall and
   suppress the page-level checks — measurements taken behind a wall describe the
   wall. Otherwise exclude the challenge pages and note the exclusion.
3. **robots.txt.** Report a site-wide block; a block aimed at AI assistant agents
   (separating *retrieval* agents, which decide whether the brand appears in live
   answers, from *training* agents, which are a different decision); a block aimed
   at search crawlers; and disallowed paths that do not look private.
4. **Per-page directives.** `noindex` and `none` (not indexable), and
   `nosnippet` / `noarchive` / `max-snippet:0` — which permit indexing but forbid
   the quotable extract, the exact unit an assistant cites.
5. **Render gap.** Flag pages whose served HTML carries almost no text while
   showing app-shell markers, a state blob, or a text-to-bytes ratio under 3%.
   Severity scales with the PageRank mass affected. Signals and thresholds:
   `references/render-gap-signals.md`.
6. **Structured data.** Parse every JSON-LD block. Report: none at all; present but
   unparseable (silently discarded, and worse than absent because it looks right);
   present but missing the fields that answer questions; coverage below half the
   crawled pages; and a homepage with no Organization/LocalBusiness/Person/WebSite
   identity block. Field requirements: `references/structured-data-requirements.md`.
7. **Machine readability.** Missing or duplicated titles, missing meta
   descriptions, missing `lang`, missing H1 on high-PageRank pages, and pages that
   are image-heavy with little text and no alt text — where the facts are locked
   inside pictures.
8. **Canonicalisation.** Duplicate origins serving 200 without redirecting,
   soft-404s, missing canonicals on key pages, canonicals pointing off-site.
9. **Agent surfaces.** Missing sitemap (a finding); missing `/llms.txt` (a
   proactive recommendation, not a defect).
10. **Hand the judgement calls up.** Emit `agent_review` tasks for quotability
    (does the served text state, in one plain sentence, what this is) and schema
    fit (which schema types this site's actual content would justify).

```
python3 scripts/audit.py --workdir <WORKDIR> --out <WORKDIR>/findings/crawl-render.json
```

## Output

`{skill, site, pages_analysed, findings[], agent_review[], proactive[], metrics, notes}`.
Each finding carries `key`, `severity_base`, `category`, `mechanism`, `evidence`
with the numbers behind it, `affected_urls`, `pagerank_mass_affected` and a
`suggested_action`. Findings prone to a false positive on some site shapes carry a
`gate` for the orchestrator's agent to resolve.

## False-positive guards

- Challenge pages are excluded from every page-level measurement.
- Error responses (4xx/5xx) are parsed for evidence but never measured as content.
- Blocked paths that look private (`/admin`, `/cart`, `/checkout`, `/search`, …)
  are not reported as content blocks.
- "Facts locked in images" and "thin served text" are gated: the agent confirms the
  pages are meant to carry content before either is reported.
- Missing Product schema is never asserted from a URL pattern; the schema-fit task
  asks the agent which types the site's actual content justifies.

## References

- `references/render-gap-signals.md`
- `references/structured-data-requirements.md`
