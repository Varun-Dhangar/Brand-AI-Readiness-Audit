# Engagement signals

The visitor this skill models is specific: they arrived from an AI assistant's
answer or a search result, they landed mid-site rather than on the homepage, they
have one question, and they are often on a phone. Every check below is written for
that visitor.

## Graph-derived signals

| finding | condition | why it is an engagement problem, not just a crawl one |
|---|---|---|
| `unreachable-by-clicking` | `hops_from_home` is null, link discovery exhausted | the page exists only for someone who already has its URL |
| `orphan-pages` | in-degree 0, link discovery exhausted | nothing leads there, from anywhere |
| `pages-linked-only-from-boilerplate` | in-degree > 0 but content in-degree 0 | the content never recommends it; only the menu mentions it |
| `content-buried-deep` | 4+ hops from the homepage | a hunt, not a path |
| `dead-end-pages` | the page's own internal link count is 0 | the reader finishes and is offered nothing |
| `no-navigational-hierarchy` | PageRank Gini < 0.12 **and** > 40% of pages have boilerplate-only inbound links | everything is equally important, which means nothing is signposted |
| `hub-and-spoke-structure` | Gini > 0.62 **and** average out-degree < 6 | every journey has to go back through the homepage |
| `no-consistent-global-navigation` | no shared nav target **and** under 30% of pages carry any nav markup | orientation resets on every page |
| `navigation-drowns-the-content` | boilerplate links outnumber body links more than 4:1 | the reader is handed a menu instead of a next step |

Orphan and unreachable findings are withheld when the crawl was truncated by its
page cap — at that sample size the evidence cannot distinguish "nothing links here"
from "the crawl stopped early".

## Page-level signals

- **Missing viewport meta.** A phone renders the page at desktop width. This is the
  fastest way to lose a visitor who tapped a link inside a chat app, which is where
  a large share of assistant-referred traffic comes from.
- **Multiple H1s.** Both a skimming reader and a summarising machine have to guess
  the subject.
- **Server response time.** Median and p90 of time-to-full-response for the HTML
  document alone — no images, no scripts. The experienced load is always slower, so
  this is a floor, and the finding says so.
- **Heavy pages.** Over 1.2 MB of HTML, or 35+ external scripts.
- **Images without alt text** on image-heavy pages. Accessibility first; also the
  only route by which the content of an image reaches a text-based reader.
- **Broken internal links.** Only statuses that mean *missing* (400, 404, 410, 500,
  502, 504). 403, 429 and 503 are refusals aimed at the auditor and are reported by
  `crawl-render-audit` as a bot wall — counting them here would blame the site for
  blocking the crawler.

## Where the deterministic check deliberately stops

`no-next-step-offered` fires only when a page offers **no onward step at all**: no
call-to-action phrasing, no mailto/tel link, no form, and no body-content link.
That is a fact, and it is safe to assert.

Whether an existing next step is a *good* one — clear, specific, addressed to the
question the visitor arrived with — is judgement, and a regex answering it would be
wrong on every site whose copy does not match the author's expectations. So it goes
to the agent's `orientation_review` task, with the page's above-the-fold text and
link anchors supplied as evidence, and an instruction to quote what it judged.

This is the same division the whole marketplace runs on, and it is why the clean-site
regression test produces zero findings: everything a rule cannot settle is a
question, not a claim.

## Utility pages

Privacy, terms, legal, cookies, accessibility, sitemap, thank-you, 404, login,
register, cart and checkout pages are excluded from the orphan, dead-end, buried,
deep and no-next-step findings. They are legitimately shallow, legitimately
footer-linked, and reporting them is noise that buries the real findings.
