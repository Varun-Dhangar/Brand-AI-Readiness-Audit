# Workdir evidence contract

Everything downstream reads these files. They are the interface between the skill
that touches the network and the skills that do not.

```
<workdir>/
  crawl/
    index.json            crawl manifest
    pages/<id>.json       one parsed record per fetched HTML page
    raw/<id>.html         HTML as served (pre-JavaScript)
  graph/
    graph.json            nodes, edges, scores, metrics, budget
  findings/               written by the consumer skills
  collect/                written by the orchestrator
```

`<id>` is the first 16 hex characters of the SHA-1 of the normalised URL.

## crawl/index.json

| field | meaning |
|---|---|
| `base_url`, `origin`, `registrable_domain` | what was audited |
| `caps` | the caps actually used, including `delay_used` and `crawl_delay_capped` |
| `robots` | status, sitemaps, per-agent `can_fetch_root` and `crawl_delay`, `blocks_all`, raw excerpt |
| `well_known.files` | status/bytes/excerpt for `/llms.txt`, `/llms-full.txt`, `/ai.txt`, `/sitemap.xml`, `/humans.txt` |
| `well_known.soft_404` | probe URL, status, `is_soft_404` |
| `well_known.origin_variants` | http and www/non-www variants: status, final URL, `redirects_to_canonical` |
| `entry_urls`, `sitemap_seeded_urls` | where the crawl started and what came from the sitemap pool |
| `link_discovery_exhausted` | link-following ran out before the caps did |
| `crawl_truncated` | the page cap stopped the crawl with work outstanding |
| `blocked_by_robots`, `errors` | what was skipped and why |
| `pages` | per URL: status, depth, `elapsed_ms`, bytes, content type, selected headers, `parsed_id` |

## crawl/pages/&lt;id&gt;.json

`url`, `final_url`, `status`, `depth`, `elapsed_ms`, `bytes`, `headers`, `section`,
`title`, `lang`, `meta` (all name/property/http-equiv pairs), `canonical`,
`alternates`, `headings` (level + text, in order), `h1_count`, `text` (first 20 000
chars of visible text), `text_chars`, `word_count`, `above_fold_text`,
`internal_targets`, `links` (target, internal, anchor, nofollow, **boilerplate** =
inside nav/header/footer/aside), `internal_link_count`, `boilerplate_link_count`,
`external_domains`, `images` (count / missing_alt / no_dims / lazy), `scripts`
(external / inline / inline_bytes / jsonld / defer_or_async), `html_bytes`,
`noscript_chars`, `jsonld_raw` (raw block text), `microdata`, `rdfa`, `forms`,
`search_inputs`, `iframes`, `app_shell_markers`, `state_blob`, `years_mentioned`,
`copyright_strings`, `iso_dates`, `time_tags`.

Pages with a 4xx/5xx status are parsed and stored — their content is evidence of a
bot wall, a soft 404 or a maintenance page — but they are **not** graph nodes and
their links are not followed. Consumers filter them out of page-level measurements.

## graph/graph.json

- `home_url`, `entry_urls`, `nav_core`, `ranking` (URLs by PageRank, descending)
- `nodes[url]`: `pagerank`, `pagerank_content_only`, `pagerank_home_biased`,
  `pagerank_rank`, `pagerank_percentile`, `hub_score`, `authority_score`,
  `hops_from_home`, `in_degree`, `in_degree_content`, `out_degree`,
  `out_degree_content`, `internal_links_on_page`, `boilerplate_only_inlinks`,
  `sitemap_seeded`, `depth`, `word_count`, `elapsed_ms`, `bytes`, `section`
- `edges_out`, `edges_out_content`
- `orphan_urls`, `unreachable_from_home_urls`, `deep_urls`, `dangling_urls`,
  `boilerplate_only_urls` (the first two are empty unless link discovery was
  exhausted)
- `metrics`: node/edge counts, `avg_out_degree`, `pagerank_gini`,
  `pagerank_entropy_normalised`, `pagerank_mass_top3`, depth statistics, dangling
  and orphan counts, `boilerplate_only_ratio`, `nav_core_size`,
  `median_response_ms`, `broken_internal_pages`, `crawl_truncated`,
  `link_discovery_exhausted`, `sitemap_seeded_pages`
- `budget.deep_check_urls`: the pages the expensive checks should examine, with
  the rationale and the PageRank mass they cover

## Consumer contract

A consumer skill:

1. reads `crawl/index.json`, `graph/graph.json` and every `crawl/pages/*.json`;
2. drops pages with status ≥ 400 and anti-bot challenge pages before measuring;
3. emits `{findings[], agent_review[], proactive[], metrics, notes}` where each
   finding carries `key`, `severity_base`, `category`, `mechanism`, `evidence`,
   `affected_urls`, `pagerank_mass_affected` and `suggested_action`, plus an
   optional `gate` for the orchestrator's agent to resolve;
4. makes no network calls.
