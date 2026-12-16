---
name: freshness-corroboration
description: Audit whether a brand's claims can be trusted and resolved by a machine - whether the facts assistants are asked for (what it does, founding year, location, pricing, leadership, contact) exist as extractable sentences at all, whether the content looks current or abandoned, whether anything outside the brand's own domain corroborates its claims, and whether the brand name is unambiguously identifiable. Use when a brand is described wrongly, confused with another entity, quoted with stale facts, or ignored in favour of competitors that say the same things. Offline analyser over a site-graph-pagerank workdir; hands the off-site corroboration to the executing agent.
allowed-tools:
  - Bash
  - Read
  - WebSearch
  - WebFetch
metadata:
  version: 1.0.0
  marketplace: brand-ai-readiness-audit
  reads: site-graph-pagerank workdir
---

# Freshness and corroboration (off-site trust)

Being readable is not the same as being believed. Machines prefer facts that are
stated plainly, dated, and repeated by sources that are not the brand itself — and
they need to be sure which entity the facts belong to. This skill audits those
three things: **is the fact here at all**, **is it current**, and **does anything
else say it about this brand and not a namesake**.

## When to use

When a brand is described inaccurately, mixed up with another company, quoted with
out-of-date facts, or simply not chosen as a source. Run after
`site-graph-pagerank`.

## Inputs

`--workdir` — a workdir produced by `site-graph-pagerank`.

## Procedure

1. **Identify the entity.** Rank brand-name candidates from Organization/Person
   JSON-LD, `og:site_name` and title suffixes. Competing names of similar
   frequency are reported as inconsistent self-naming.
2. **Inventory identity links.** Collect `sameAs` targets and outbound links to
   identity domains (Wikipedia, Wikidata, LinkedIn, Crunchbase, GitHub, app stores,
   review sites, maps listings). Report: no `sameAs` anywhere; and no link to any
   independent, structured record. `sameAs` counts even when it appears only in
   JSON-LD — that is what the property is for.
3. **Test claim extractability.** For each fact type assistants are actually asked
   for — what it does, founding year, location, pricing, leadership, contact,
   scale — search the served text for a plain statement. Report the ones with no
   statement anywhere on the crawled site, and any pricing page that contains no
   price. Patterns: `references/claim-and-entity-signals.md`.
4. **Test freshness.** Stale footer copyright years; article pages with no visible
   or structured date; a site whose newest date anywhere is years old. Section
   index pages (`/blog`, `/press`) are exempt from the date requirement — only
   pages *below* a section are treated as articles.
5. **Test the corroboration trail.** Count distinct non-social external domains
   linked, and look for a press/coverage section. A site that points at nothing
   outside itself gives a machine no path to a second source.
6. **Hand the off-site half up.** Emit `agent_review` tasks: extract the checkable
   claims verbatim; check each against independent domains; judge name-collision
   risk; verify that the `sameAs` targets resolve and describe the same entity.

```
python3 scripts/audit.py --workdir <WORKDIR> --out <WORKDIR>/findings/freshness.json
```

## The honest boundary

Corroboration is, by definition, about the rest of the web, and this skill makes no
network calls. So it does the half a script can do — decide which claims matter and
prove whether they are stated in extractable text — and hands the other half to the
executing agent as tasks bound to that evidence.

If the agent has no search or fetch tool, the correct behaviour is to mark every
claim `corroboration_unverified`, lower confidence, and say so in the finding. It is
never to answer from recall: an assistant's memory of a brand is exactly the thing
under audit, so using it as evidence would make the audit circular.
`references/corroboration-protocol.md` sets this out.

## Output

`{skill, site, findings[], agent_review[], proactive[], metrics, notes}`, with
`metrics` listing the brand-name candidates, the identity domains found, and which
claim types were found versus missing.

## False-positive guards

- Anti-bot challenge pages are excluded before anything is measured.
- Section indexes are not treated as undated articles.
- Inconsistent brand naming is gated: the agent confirms the strings are competing
  names for one entity, not a brand plus its legal entity name or a sub-brand.
- "The content is abandoned" is gated: an archive or changelog is allowed to be old.
- A pricing page with no price is gated on the page genuinely being a pricing page
  with prices absent from the served text.

## References

- `references/claim-and-entity-signals.md`
- `references/corroboration-protocol.md`
