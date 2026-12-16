# PageRank as an audit instrument

## The computation

Standard PageRank by power iteration over the directed graph of internal links
between successfully-fetched HTML pages.

```
PR(v) = (1 - d) * t(v)  +  d * ( Σ_{u → v} PR(u)/outdeg(u)  +  dangling_mass * t(v) )
```

- `d` = 0.85 (damping)
- `t` = teleport vector; uniform unless stated otherwise
- dangling mass (pages with no internal out-links) is redistributed over `t`, which
  keeps the total mass at exactly 1.0
- iteration stops when the L1 delta falls below 1e-10, or at 200 iterations
- nodes are sorted before iteration, so the result is byte-identical across runs

Brin & Page's original algorithm; the Stanford patent has expired. Implemented in
~30 lines of standard library so the marketplace has no dependency on `networkx`
(which is used automatically if present, but never required).

## Three variants, three different questions

| variant | teleport / edges | question it answers |
|---|---|---|
| `pagerank` | uniform, all internal links | Where does structural weight sit? |
| `pagerank_content_only` | uniform, body-content links only (nav/header/footer/aside excluded) | Does this page earn its position, or is it propped up by a repeated menu? |
| `pagerank_home_biased` | teleport concentrated on the homepage | Where does a reader or crawler that starts at the homepage actually end up? |

A page with high `pagerank` and near-zero `pagerank_content_only` is in the global
navigation and nowhere else — a common shape for pricing and contact pages, and a
real engagement defect when the page is commercially important.

Also computed: HITS hub and authority scores (hubs are the site's navigational
spines), `hops_from_home` by BFS (`null` = unreachable by clicking), and in/out
degree with and without boilerplate.

## What the shape metrics mean

- **Gini of the PageRank distribution.** Near 0 means every page is equally
  important — no hierarchy, which usually indicates the link structure *is* the
  global menu repeated. Above ~0.6 with low average out-degree means hub-and-spoke:
  weight pooled on a few pages, content pages not linking to each other.
- **Normalised entropy.** The same idea from the other direction; reported
  alongside Gini because either alone is easy to misread on small samples.
- **`pagerank_mass_top3`.** How concentrated the site is. Useful as a sanity check
  on the other two.
- **`nav_core`.** Internal targets appearing in the boilerplate of at least 60% of
  crawled pages — the site's actual shared navigation, as opposed to the one in the
  design.

None of these is a finding on its own. Each is evidence a finding must cite.

## The three jobs PageRank does in this audit

1. **Budget allocation.** Deep checks run on the top-`k` pages by PageRank, plus
   one representative page per otherwise-unrepresented URL section. A bounded
   audit stays representative instead of examining whatever the crawler happened
   to reach first.

2. **Severity weighting.** `pagerank_mass_affected` is the share of the site's
   internal PageRank held by the pages a finding affects. For the checks where
   breadth genuinely changes the problem, it escalates severity
   (`audit-orchestrator/references/severity-model.md`).

3. **The importance-vs-authority join.** The agent classifies what each top page is
   *for*; PageRank says where the site's own links put it. A page that is
   commercially important and structurally buried is the audit's highest-value
   finding, and neither signal can produce it alone.

## Limits, stated plainly

- This is **internal** PageRank. It says nothing about external authority; no
  meaningful slice of the wider web can be crawled inside a five-minute budget, and
  attempting it would violate the marketplace's rate-limiting rules. Cross-web
  standing is approached differently, in `freshness-corroboration`, as a
  corroboration count rather than a link-graph score.
- It is computed over a **sample** when a site exceeds the page cap. `graph.metrics.crawl_truncated`
  records this, and the findings that a sample cannot support (orphans, unreachable
  pages) are withheld rather than guessed.
- Pages assembled entirely in JavaScript expose no `<a href>` to a non-executing
  reader. Their absence from the graph is not a measurement error — it is the same
  invisibility the render-gap check reports, seen from the graph's side.
