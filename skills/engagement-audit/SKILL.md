---
name: engagement-audit
description: Audit whether a visitor who arrives on a page - from an AI assistant's citation, a search result or a link - can tell where they are, reach what they came for, and take a next step. Uses the site's own link graph and PageRank distribution as an orientation model: orphan and unreachable pages, pages linked only from the footer, dead ends, content buried four clicks deep, flat or hub-and-spoke link structures, broken internal links, missing mobile viewport, slow or heavy pages, and pages that offer no onward action. Use when traffic arrives but does not convert or explore. Offline analyser over a site-graph-pagerank workdir.
allowed-tools:
  - Bash
  - Read
metadata:
  version: 1.0.0
  marketplace: brand-ai-readiness-audit
  reads: site-graph-pagerank workdir
---

# Engagement audit (on-site)

Getting cited is half the problem. The visitor who follows the citation arrives
mid-site, with a question already in mind and no context — no homepage tour, no
navigation history, often on a phone. This skill audits what happens next.

## The graph is the orientation model

A site's internal link structure is the path a visitor has to walk, so the graph
metrics `site-graph-pagerank` computes are engagement measurements, not just
crawl measurements:

| graph fact | what the visitor experiences |
|---|---|
| page unreachable from the homepage by links | it does not exist for anyone who did not have its URL |
| inbound links only from nav/footer boilerplate | nothing in the content ever leads them there |
| page links nowhere internally (dead end) | they read, and the site offers nothing next |
| four or more hops from the homepage | it is effectively hidden behind a hunt |
| PageRank almost perfectly flat + mostly boilerplate links | there is no hierarchy; the site is a repeated menu |
| top 3 pages hold most of the weight, low out-degree | hub-and-spoke: every journey goes back through the homepage |

This is also where the two halves of the Round-2 problem meet: the same missing
link hides a page from the crawler *and* from the reader.

## Inputs

`--workdir` — a workdir produced by `site-graph-pagerank`.

## Procedure

1. Exclude anti-bot challenge pages and error responses; they have no navigation
   or headings by construction and would manufacture findings.
2. **Graph shape.** Unreachable pages, orphans, boilerplate-only pages, pages four
   or more hops deep, dead ends (judged on the page's own internal links), and the
   distribution shape (Gini, entropy, top-3 mass, average out-degree). Orphan and
   unreachable findings are withheld when the crawl was truncated by its page cap.
3. **Page level.** Missing mobile viewport; more than one H1; image-heavy pages
   with little alt text; pages over 1.2 MB or 35+ external scripts; server response
   time (median and 90th percentile, document only).
4. **Broken internal links.** Only 4xx/5xx that mean *missing* — 403, 429 and 503
   are refusals aimed at the auditor, and are reported as a bot wall by
   `crawl-render-audit`, not blamed on the site's links.
5. **Orientation.** No site search on a large site; no breadcrumbs on deep pages;
   navigation links vastly outnumbering links inside body content; and pages that
   offer no onward step *of any kind* — no call to action, no contact link, no
   form, no body-content link.
6. **Hand the judgement calls up.** Emit `agent_review` tasks: for the top pages,
   whether the first screen says what this is and who it is for, whether a specific
   next action exists, and whether the page answers the question that would have
   caused an assistant to cite it; plus a journey review over the link graph.

```
python3 scripts/audit.py --workdir <WORKDIR> --out <WORKDIR>/findings/engagement.json
```

## Output

`{skill, site, findings[], agent_review[], proactive[], metrics, notes}`. The
"pages linked only from boilerplate" finding carries a gate that escalates it when
the agent classifies an affected page as commercially important — a legal page in
the footer is normal, a pricing page there is not.

## False-positive guards

- Utility pages (privacy, terms, cart, login, 404, …) are excluded from orphan,
  dead-end, buried and deep-page findings.
- Deliberately narrow "no next step": the deterministic check fires only when a
  page offers no onward step at all. Whether an existing next step is a *good* one
  is a judgement call and belongs to the agent's orientation review.
- Navigation findings require most pages to genuinely lack navigation markup, not
  merely to disagree about which links are shared.
- Every graph-derived finding is withheld when the sample cannot support it.

## References

- `references/engagement-signals.md`
