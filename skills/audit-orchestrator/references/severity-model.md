# Severity model

## Definitions

| severity | meaning |
|---|---|
| **critical** | The site cannot be found, read or used by a machine at all, or a large share of it cannot. Nothing else matters until this is fixed. |
| **high** | A specific, load-bearing capability is broken: a page that should be citable cannot be quoted, a key fact does not exist in readable text, an important page is unreachable. |
| **medium** | A real defect that reduces how often the brand is found, trusted or acted on, but the site still works. |
| **low** | Hygiene. Worth fixing, cheap to fix, not urgent. |

A check's **base severity** is what its author decided the defect is worth in
isolation. The report's severity may differ, and `severity_reason` on every finding
says which rule applied.

## Prevalence weighting

Severity is not only "which check fired" — it is "how much of the site this
actually affects". `pagerank_mass_affected` is the share of the site's internal
PageRank held by the affected pages, and it is the weighting.

```
if the finding is page-scoped
and its key is in PREVALENCE_SENSITIVE
and pagerank_mass_affected >= 0.35
and it affects at least 3 pages:
        severity = base + 1 level, capped at "high"

if the finding is page-scoped
and its key is in PREVALENCE_SENSITIVE
and pagerank_mass_affected <= 0.02
and it affects exactly 1 page
and base is high or critical:
        severity = base - 1 level
```

Three guards keep this honest:

1. **Only prevalence-sensitive checks are re-weighted.** A render gap across a
   third of a site's weight is materially worse than the same gap on one page. "No
   structured data anywhere" is exactly as serious on a 9-page site as on a
   900-page one, and inflating it because the site is small would be an artefact,
   not a finding. The list is explicit in `scripts/run_audit.py`.

2. **Site-scoped findings are never re-weighted.** When a finding's affected URLs
   are just the homepage or the origin — robots.txt rules, canonical origin,
   entity identity — "affected PageRank mass" is not a meaningful quantity. These
   keep their base severity.

3. **Prevalence can raise a finding to high, never to critical.** Critical is
   reserved for defects that are fatal by nature, which the checks themselves set
   as a base severity. Letting breadth manufacture criticals also let severities
   compound when a gate had already escalated a finding — an early version of this
   model did exactly that, and reported a footer-linking problem as critical.

## Gate escalation

Some findings change meaning depending on what the affected page is *for*. A legal
page reachable only from the footer is normal; a pricing page in the same position
is a defect. These carry `escalate_if_page_type_in`, and the agent's page
classification decides it. Escalated findings are marked `detection: "hybrid"` and
their evidence line names the pages that triggered it.

## Ordering

Findings are sorted by severity, then by affected PageRank mass, then by key (so
the order is stable across runs). Ids `F-001…` are assigned after sorting, and the
prioritised action list follows the same order — so "fix them in the order they
appear" is correct advice.

## Scores

`scores.discoverability`, `.trust` and `.engagement` start at 100 and subtract
25/12/5/2 per critical/high/medium/low finding in that category, floored at 0.

This is a comparison aid between runs of the same site — did the fixes move it —
and nothing more. It is not calibrated against any external benchmark, it is not
comparable between sites of different sizes, and the report says so in the `method`
field rather than leaving a reader to assume otherwise.
