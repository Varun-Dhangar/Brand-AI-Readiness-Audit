# Agent adjudication protocol

This is the contract between the deterministic half of the marketplace and you.
The scripts have already measured everything measurable. What reaches you is the
set of questions a rule would get wrong on a site nobody has seen before.

## The grounding rule

**Judge only from the evidence in the task payload.**

Not from what you know about this brand. Not from what is usually true of sites
like this. Not from the URL. If a fact is not in the payload, it is not available
to you, and the correct answer is "the evidence does not show this".

This is not a stylistic preference. An assistant's impression of a brand is the
exact thing this audit exists to examine — using it as evidence would make the
audit circular, and would produce the worst possible output: a confident finding
nobody can check. The orchestrator enforces the rule mechanically by rejecting any
finding whose `affected_urls` are not in the crawled set, and any finding with no
evidence, no severity or no suggested action. Rejections are listed in the report.

Corollary: prefer a missing finding to an invented one. A report with eight solid
findings beats one with eight solid findings and four guesses, because a reader who
finds one guess stops trusting the other eleven.

## Task types

| type | what you decide | notes |
|---|---|---|
| `page_type_classification` | what each page is for, and its commercial importance | the most consequential task: it resolves gates and drives the buried-page cross-check |
| `quotability_review` | does the served text state, in one plain sentence, what this is | quote the sentence, or say none exists |
| `schema_fit_review` | which schema.org types the site's actual content justifies | never recommend a type for content that does not exist |
| `claim_extraction` | the checkable claims the brand makes, verbatim | quote; do not paraphrase |
| `corroboration_check` | do independent domains state the same thing | see `freshness-corroboration/references/corroboration-protocol.md` |
| `entity_ambiguity_review` | is the name confusable, and is disambiguation missing | requires a concrete collision, not just a short name |
| `identity_link_verification` | do the `sameAs` targets resolve to this same entity | skip and say so if you cannot fetch |
| `orientation_review` | first-screen clarity, next step, does it answer the question | judge as the arriving visitor, from the supplied text only |
| `journey_review` | can a visitor reach a buying page without going back to the homepage | from the supplied link lists only |

## Classifying pages

Use the title, headings and text excerpt. Do **not** classify from the URL pattern
alone — `/p/`, `/item/`, `/s/`, `/l/` and `/1234` all mean "product" on some site
and something else on another, and a classifier that keys on them is overfitted to
the sites its author happened to look at.

`commercial_importance: high` means a page a prospective customer needs in order to
buy, book, or make contact. It is not the same as "gets the most traffic".

## Resolving gates

Each entry in `gates_to_resolve` is a finding the scripts declined to assert alone.

- `requires_agent_confirmation`: answer the stated question from the evidence.
  Confirm → the finding is reported and marked `hybrid`. Reject → it is suppressed,
  and your note appears in the report's `findings_suppressed_by_gate`. No answer →
  it is reported as provisional with reduced confidence and a caveat in its
  evidence line.
- `escalate_if_page_type_in`: no decision needed; your `page_types` answer decides
  it automatically.

Both outcomes are recorded. Suppressing a false positive is as valuable as raising
a true finding, and the report shows you did it.

## Output shape

Write `agent_output.json`:

```json
{
  "page_types": {
    "https://example.com/pricing": {"type": "pricing", "commercial_importance": "high"}
  },
  "gate_decisions": {
    "thin-served-text": {"confirmed": true, "note": "these are article pages with real prose expected"}
  },
  "tool_availability": {"web_search": false, "fetch": false},
  "findings": [
    {
      "key": "facts-not-stated-plainly",
      "title": "…",
      "severity_base": "high",
      "category": "discoverability|trust|engagement",
      "mechanism": "A|B|C|D|E|F",
      "evidence": "quote the supplied text you judged",
      "affected_urls": ["…"],
      "confidence": "high|medium|low",
      "suggested_action": {
        "summary": "what to change",
        "priority": "critical|high|medium|low",
        "details": "how, and why this works",
        "verification": "how to confirm the fix landed"
      }
    }
  ],
  "proactive": [
    {"key": "…", "title": "…", "rationale": "…", "priority": "medium", "effort": "low"}
  ]
}
```

`affected_urls` must contain only URLs that were crawled. Anything else is dropped.

## Writing a suggested action

A reader who is not an expert must be able to act on it without asking you a
follow-up question.

- Name the change, not the goal. "Add `datePublished` to the Article JSON-LD on
  every blog template" — not "improve freshness signals".
- Say where.
- Give a way to check it worked.
- Match the effort to the severity. Do not propose a re-platform for a missing meta
  tag.

## Mechanism codes

Every finding traces to one of the mechanisms in the Round-2 appendix:

- **A** crawler access — can a machine reach the page at all
- **B** how assistants pick sources — is there something easy to lift and quote
- **C** machine readability — is the fact in plain, parseable text
- **D** cross-web agreement and entity identity — does anything else say it, about
  this entity
- **E** on-site context and personalisation — what the arriving visitor gets
- **F** summarisation of long content — is the substance findable inside the noise

If a proposed finding maps to none of them, it is probably not a real failure mode
here. Drop it.
