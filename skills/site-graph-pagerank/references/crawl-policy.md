# Crawl policy

## What this crawler will never do

- No method other than GET (and HEAD for probes). No POST, PUT, PATCH, DELETE.
- No authentication, no credentials, no cookies carried between hosts, no session
  reuse. Nothing that would enter an authenticated area.
- No form submission, no interactive elements, no writes of any kind.
- No requests outside the registrable domain of the audited site.
- No path disallowed by robots.txt for our user-agent or for `*`. The well-known
  probes are checked against robots.txt too.
- No attempt to defeat, bypass or fingerprint-spoof around bot protection. When a
  site refuses, that refusal is reported as a finding, not worked around.

`--ignore-robots` exists for exactly one reason: the offline selftest runs against
a local fixture server. It must never be used against a real site.

## Politeness

- Identifies itself honestly: `BrandAIReadinessAudit/1.0 (+read-only site audit;
  respects robots.txt)`.
- Concurrency defaults to 4, with a small inter-request delay.
- Any `Crawl-delay` in robots.txt is honoured, capped at 2 s so one hostile value
  cannot consume the whole time budget; when it is capped, the run records
  `crawl_delay_capped: true` so the report can say the crawl was shallower than
  intended.
- Page cap (60), depth cap (4), per-request timeout (8 s) and a hard wall-clock
  budget (150 s). The loop stops when fewer than 8 seconds remain, so it always
  exits cleanly rather than being killed mid-write.
- Response bodies are read up to 3 MB; raw HTML is stored up to 400 000 characters.

## Crawl order, and why it matters

Breadth-first **from the homepage**, following internal links. The sitemap is a
fallback pool, used only after link-following is exhausted, and sampled round-robin
across URL path sections.

This ordering is not incidental. Seeding a bounded crawl from a large sitemap —
which is usually alphabetical — fetches a set of unrelated leaf pages that link to
almost nothing in the sample. The result is a graph with near-zero edges, and every
graph-shape check then fires: everything looks orphaned, everything looks like a
dead end, no navigation looks shared. An early version of this crawler did exactly
that against a real site, and the false positives are what motivated the current
order.

## Claims the sample can and cannot support

| claim | requires |
|---|---|
| this page is a dead end | the page's own internal link count is zero — always sound |
| this page has no inbound links | link-following exhausted (`link_discovery_exhausted`) |
| this page is unreachable from the homepage | link-following exhausted |
| the site is flat / hub-and-spoke | at least 8 nodes in the graph |
| this share of PageRank is affected | any sample, but the number is a share of the sample |

When `crawl_truncated` is true, the withheld findings stay withheld. The report
says the graph is a PageRank-ranked sample rather than the whole site.

## Well-known probes

Five files (`/llms.txt`, `/llms-full.txt`, `/ai.txt`, `/sitemap.xml`,
`/humans.txt`), one random nonsense URL (soft-404 detection), and two origin
variants (http, and www/non-www) to detect a site answering on two addresses
without redirecting. Eight requests total, once per audit.
