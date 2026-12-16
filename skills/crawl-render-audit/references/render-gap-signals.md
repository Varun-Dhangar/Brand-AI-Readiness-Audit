# Detecting a JavaScript render gap without a browser

## The problem

Most retrieval agents fetch HTML and do not execute JavaScript. A page whose
content is assembled in the browser is complete to a human and empty to them. The
naive way to detect this is to render the page headlessly and diff it against the
raw HTML. That requires a browser binary — a dependency the grading machine may not
have, and a download that can exceed the submission's size and time budgets.

So the primary detection is signal-based over the served HTML, and the headless
diff is an optional confirmation when a browser happens to be available.

## Signals

| signal | what it indicates |
|---|---|
| served text under `--thin-words` (default 120 words) | there is little to read before JS runs |
| app-shell markers: `id="root" \| "app" \| "__next" \| "___gatsby"`, `data-reactroot`, `ng-app`, an empty `<div id="app"></div>` | a client-side application mount point |
| a state blob: `__NEXT_DATA__`, `window.__NUXT__`, `__APOLLO_STATE__`, `__INITIAL_STATE__`, `__PRELOADED_STATE__` | the content exists, as JSON, addressed to the framework rather than to a reader |
| text-to-bytes ratio under 3% | the response is mostly code |
| five or more external scripts | corroborating, never sufficient on its own |
| `<noscript>` with almost no text | no fallback for a non-executing reader |

## Decision

A **render gap** is reported when the served text is thin **and** at least one
structural signal is present (app shell, state blob, or a text ratio under 3%).
Thinness alone is reported separately, at lower severity, as `thin-served-text`,
and is gated on the agent confirming the page is meant to carry content.

Severity scales with reach, because that is what changes the consequence:

| PageRank mass of affected pages | severity |
|---|---|
| > 30% | critical |
| 10–30% | high |
| < 10% | medium |

## Why the state blob matters most

A page carrying `__NEXT_DATA__` with the product name and price inside it is the
clearest possible case: the fact exists, it is in the response, and it is
unreachable to anything that does not run the framework. That is a fix with an
obvious shape — server-render the same values into the HTML — and it is worth
stating in the finding, because the owner often believes the data "is on the page".

## Optional headless confirmation

If Playwright or a similar tool is available in the environment, a confirming diff
is possible: render the page, extract the visible text, and compare its length with
the served text. A ratio above roughly 3:1 confirms the gap and gives a concrete
number for the report. This is never required, is never installed by the audit, and
its absence does not change the finding — only the strength of the evidence line.

## False positives to avoid

- A short page is not necessarily a broken page. A contact page with 60 words and
  no app shell is fine.
- Progressive enhancement is not a render gap: if the served HTML already carries
  the headline, the description and the key facts, scripts on top of it are
  irrelevant to this check.
- Login pages, redirects and utility endpoints are legitimately thin. That is what
  the gate on `thin-served-text` is for.
