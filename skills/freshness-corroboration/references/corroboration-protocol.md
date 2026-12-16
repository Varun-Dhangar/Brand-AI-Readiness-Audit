# Corroboration protocol

Corroboration is a claim about the rest of the web. No script inside this
marketplace can settle it, so this file defines exactly how the executing agent
must settle it — and what to do when it cannot.

## Why it matters

Machines treat a fact repeated across independent domains as more reliable than a
fact that exists in one place. A brand whose every claim lives only on its own site
is fragile: an assistant with nothing to cross-check either hedges, prefers a
competitor that is corroborated, or fills the gap from an adjacent entity — which
is where confident wrong answers about a brand come from.

## Procedure for the agent

1. **Extract first.** From the supplied page excerpts, pull 5–8 checkable claims,
   each quoted verbatim with the URL it came from. Do not paraphrase into something
   easier to search — the wording is part of the evidence.
2. **Search per claim.** For each, search for the specific fact, not the brand
   name. Count how many **distinct domains not owned by the brand** state it.
   Discount syndicated copies of the brand's own press release: three sites
   reprinting one release are one source, not three.
3. **Classify.**
   - 0 independent domains → `claim-uncorroborated`
   - 1 → single-source, worth noting where the claim is load-bearing
   - 2+ → corroborated; not a finding
   - any source stating something different → `claim-contradicted`, which is more
     serious than absence: a machine choosing between two versions may not choose
     yours
4. **Cite.** Name every domain you checked and what each said. A corroboration
   finding without named sources is not evidence, and will be rejected by the
   orchestrator's validation.

## When no search tool is available

Do this, exactly:

- set `tool_availability.web_search` to `false`;
- mark every claim `corroboration_unverified`;
- raise no corroboration finding, or raise it at `confidence: "low"` with the
  evidence line stating plainly that off-site verification was not performed;
- let the on-site findings (missing `sameAs`, no independent anchor, no outbound
  corroboration trail) carry the section on their own — they are measured, and they
  are sound without any external lookup.

**Never** substitute recall for verification. What a language model remembers about
a brand is exactly the thing under audit; using it as evidence would make the audit
circular and would produce the most damaging failure mode available here — a
confident, unfalsifiable, wrong finding.

## Entity ambiguity

Judge a collision only where one exists. A short or common-word brand name is not
by itself a finding: it is a finding when the name actually returns a different,
better-known entity **and** the site offers no disambiguating signal (no `sameAs`,
no category word near the name, no distinctive descriptor). Say which entity it
collides with, and name the specific missing signal.

## Identity link verification

For each `sameAs` target: does it resolve, is it active, and does it describe the
same entity? Report broken links, abandoned profiles, and — most importantly —
links pointing at a namesake, which actively teaches the wrong join. If external
URLs cannot be fetched, skip the task and say so rather than assuming the links are
fine.
