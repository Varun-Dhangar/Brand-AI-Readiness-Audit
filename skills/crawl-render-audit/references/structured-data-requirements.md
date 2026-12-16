# Structured data: what is checked and why

Structured data is the one place a machine can read a fact without inferring it
from prose. Its absence is not fatal; its *invalidity* is worse than its absence,
because invalid markup looks correct in the source and is discarded in silence.

## Required fields by type

Checked when a block of that type is present. Missing fields are reported as
`structured-data-incomplete`.

| `@type` | required here | why |
|---|---|---|
| `Organization` | `name`, `url` | the entity's identity |
| `LocalBusiness` | `name`, `address` | a physical business without an address cannot be resolved to a place |
| `Product` | `name`, `offers` | a product with no offer answers no purchase question |
| `Offer` | `price`, `priceCurrency` | a price without a currency is not a price |
| `Article` / `BlogPosting` / `NewsArticle` | `headline`, `datePublished` | freshness cannot be weighed without a date |
| `FAQPage` | `mainEntity` | an empty FAQ block |
| `WebSite` | `name`, `url` | site-level identity |
| `BreadcrumbList` | `itemListElement` | position in the site |
| `Event` | `name`, `startDate` | |
| `Person` | `name` | |
| `SoftwareApplication` | `name`, `applicationCategory` | |

Nested objects are walked through `@graph`, `mainEntity`, `itemListElement` and
`hasPart`, so a graph-style block is checked the same way as a flat one.

## Checks

1. **Parseability.** Every `<script type="application/ld+json">` block is parsed
   with a strict JSON parser. A failure is `structured-data-invalid` (high) and
   the parser's error message goes into the evidence.
2. **Coverage.** Share of crawled pages carrying at least one valid block, plus the
   share of *PageRank mass* those pages hold — because coverage that misses the
   highest-weight pages is not really coverage.
3. **Identity on the homepage.** No `Organization`, `LocalBusiness`, `Person` or
   `WebSite` block on the homepage is `no-identity-schema-on-homepage`: the site
   never says, in machine-readable form, what it is.
4. **Type fit.** Which types the site's content would justify is *not* decided by a
   rule. URL patterns and template names differ from site to site, and guessing is
   how a checker overfits to the sites its author happened to look at. The
   `schema_fit_review` task asks the agent which types are missing given the actual
   content, with the instruction never to recommend a type for content that does
   not exist.

## Microdata and RDFa

Detected and reported in the evidence line, but not validated. A site using
microdata correctly is not told to switch to JSON-LD; a site using neither is told
what to add.

## What is deliberately not checked

- Google rich-result eligibility. That is a search-feature question, and it changes
  often; this audit is about whether a machine can read a fact.
- `sameAs` presence. It is an identity signal, so it belongs to
  `freshness-corroboration`, which owns entity resolution. Checking it in two
  places would produce two findings for one problem.
