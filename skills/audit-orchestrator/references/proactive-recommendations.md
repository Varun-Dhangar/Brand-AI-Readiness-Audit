# Proactive recommendations

Recommendations that strengthen how a brand is found, cited and experienced **even
when no defect was detected**. They are reported separately from findings, because
a reader must be able to tell "this is broken" from "this would help".

The scripts emit the ones below automatically. The agent may add more, and should
when the site's specifics justify it — but every recommendation must be tied to
something observed about *this* site, not to a generic best-practice list.

## Emitted by the marketplace

| key | recommendation | why it is worth doing anyway |
|---|---|---|
| `quotable-fact-block` | Put two or three declarative sentences near the top of the highest-PageRank pages: what the brand is, what it sells, who it is for | Assistants quote the sentence that is easiest to lift. Most sites open with a slogan, which is unquotable because it asserts nothing checkable. |
| `publish-llms-txt` | Publish `/llms.txt` | A cheap, emerging convention: a curated plain-text index of the pages and facts you want an agent to use, instead of leaving it to infer them from navigation. One file. |
| `publish-a-facts-page` | One canonical "facts about us" page | Gives every retrieval system one unambiguous source, and gives journalists and directories something to copy accurately — which is how corroboration gets built. |
| `seed-independent-records` | Claim and maintain the independent records that matter in the category | Corroboration cannot be manufactured on your own domain. Wikidata where eligible, LinkedIn, industry directories, marketplace listings. |
| `answer-the-question-that-cited-you` | Give the top-PageRank pages a short, direct answer section | The visitor arriving from an assistant already has a question. Answering it plainly serves them and produces the text most likely to be quoted next time. |
| `cross-link-by-intent` | Cross-link content pages by reader intent, not only through the menu | Contextual links turn a single cited page into a visit, and redistribute PageRank towards the pages that convert instead of pooling it on the homepage. |

## What makes a good addition

- **Specific to what was observed.** "Add FAQPage markup to the six support pages
  that already answer questions in Q&A form" beats "consider structured data".
- **Proportionate.** Say the effort. A one-file change and a content restructure do
  not belong at the same priority.
- **Non-obvious.** Prefer recommendations the owner would not already have on a
  list: the fact block, the corroboration trail, the `llms.txt` map, the
  quotable-answer section.
- **Honest about uncertainty.** These are recommendations, not measurements. Do not
  dress one up with a number the audit did not compute.

## What not to include

- Anything already covered by a finding. A recommendation that restates a defect
  makes the report look longer without making it more useful.
- Generic marketing advice ("post more often", "start a newsletter"). Out of scope,
  and it dilutes the credibility of the technical findings.
- Anything that would require modifying the site to test. This marketplace is
  recommend-only.
