#!/usr/bin/env python3
"""
freshness-corroboration / audit.py

Off-site TRUST checks: is there a fact here at all, is it current, is it stated
anywhere but here, and is it unambiguously about this brand?
(Appendix mechanisms B, D and E.)

Pure offline analyser over the evidence site-graph-pagerank collected. It makes
no network calls of its own. Cross-web corroboration genuinely requires looking
at the rest of the web, so this skill does the part a script can do - decide
which claims matter, prove whether they are stated in extractable text, and
inventory the identity links the site offers - and hands the off-site half to
the executing agent as explicit, evidence-bound review tasks.

Usage:
    python3 audit.py --workdir ./_audit --out ./_audit/findings/freshness.json
"""
import argparse
import json
import os
import re
import sys
import time
from urllib.parse import urlsplit

SKILL = "freshness-corroboration"
VERSION = "1.0.0"
NOW_YEAR = time.gmtime().tm_year

IDENTITY_DOMAINS = {
    "wikipedia.org": "encyclopedic",
    "wikidata.org": "knowledge graph",
    "linkedin.com": "company profile",
    "crunchbase.com": "company database",
    "github.com": "code identity",
    "x.com": "social",
    "twitter.com": "social",
    "facebook.com": "social",
    "instagram.com": "social",
    "youtube.com": "social",
    "g.page": "maps listing",
    "goo.gl": "maps listing",
    "maps.google.com": "maps listing",
    "yelp.com": "reviews",
    "trustpilot.com": "reviews",
    "g2.com": "reviews",
    "capterra.com": "reviews",
    "producthunt.com": "directory",
    "bbb.org": "directory",
    "glassdoor.com": "employer profile",
    "apps.apple.com": "app store",
    "play.google.com": "app store",
}

# The claim types an assistant is actually asked for about a brand.
CLAIM_PATTERNS = {
    "founding_year": re.compile(
        r"\b(founded|established|since|started|launched|incorporated)\b[^.]{0,40}?\b(19|20)\d{2}\b",
        re.I),
    "location": re.compile(
        r"\b(headquarter(?:s|ed)?|based in|located in|offices? in|hq)\b[^.]{0,60}",
        re.I),
    "pricing": re.compile(
        r"([$€£₹¥]\s?\d[\d,.]*|\b\d[\d,.]*\s?(usd|eur|gbp|inr|per month|/mo|per year|/yr|a month))",
        re.I),
    "leadership": re.compile(
        r"\b(ceo|founder|co-founder|managing director|president|chairman|chairperson)\b",
        re.I),
    "contact": re.compile(
        r"([A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\+\d[\d\s().-]{7,}\d)"),
    "what_it_does": re.compile(
        r"\b(we (are|build|make|help|provide|offer|design|sell)|is an?\s+\w+\s+(company|platform|agency|studio|service|tool))\b",
        re.I),
    "scale": re.compile(
        r"\b(\d[\d,]*\+?\s*(customers|clients|users|employees|countries|projects|students))\b",
        re.I),
}

DATE_HINT = re.compile(
    r"\b(last updated|updated on|published|posted on|reviewed on|as of)\b", re.I)
ARTICLE_HINT = re.compile(r"/(blog|news|article|post|insights|resources|press|stories)(/|$)", re.I)
PRESS_HINT = re.compile(r"/(press|news|newsroom|media|in-the-news|coverage|awards)(/|$)", re.I)
PRICING_HINT = re.compile(r"/(pricing|plans|packages|rates|tarif|cost)(/|$)|pricing|plans", re.I)
TITLE_SPLIT = re.compile(r"\s+[|–—\-·:]\s+")


CHALLENGE_RE = re.compile(
    r"(just a moment|checking your browser|client challenge|verify (that )?you are "
    r"(a )?human|are you a robot|enable javascript and cookies|attention required|"
    r"access denied|ddos protection|browser verification|captcha|unusual traffic|"
    r"request blocked|security check)", re.I)


def challenge_urls(pages):
    """Pages that are anti-bot challenges rather than content. Judging trust signals
    from a challenge page produces pure noise, so they are excluded before anything
    is measured; crawl-render-audit reports the wall itself."""
    return {u for u, p in pages.items()
            if CHALLENGE_RE.search(" ".join([(p.get("title") or ""),
                                             (p.get("text") or "")[:1500]]))}


def load_workdir(workdir):
    with open(os.path.join(workdir, "crawl", "index.json"), encoding="utf-8") as fh:
        index = json.load(fh)
    with open(os.path.join(workdir, "graph", "graph.json"), encoding="utf-8") as fh:
        graph = json.load(fh)
    pages = {}
    pdir = os.path.join(workdir, "crawl", "pages")
    for name in sorted(os.listdir(pdir)):
        if name.endswith(".json"):
            with open(os.path.join(pdir, name), encoding="utf-8") as fh:
                rec = json.load(fh)
                pages[rec["url"]] = rec
    return index, graph, pages


def pr_mass(urls, graph):
    nodes = graph["nodes"]
    return round(sum(nodes[u]["pagerank"] for u in urls if u in nodes), 4)


def finding(key, title, severity, category, mechanism, evidence, action,
            urls=None, graph=None, detection="deterministic", confidence="high",
            gate=None, priority=None, details=None, verification=None, data=None):
    f = {
        "key": key, "skill": SKILL, "title": title, "severity_base": severity,
        "category": category, "mechanism": mechanism, "evidence": evidence,
        "detection": detection, "confidence": confidence,
        "affected_urls": sorted(urls or [])[:25], "affected_count": len(urls or []),
        "pagerank_mass_affected": pr_mass(urls or [], graph) if graph else 0.0,
        "suggested_action": {"summary": action, "priority": priority or severity,
                             "details": details or "", "verification": verification or ""},
    }
    if gate:
        f["gate"] = gate
    if data:
        f["data"] = data
    return f


# ---------------------------------------------------------------- brand identity
def brand_candidates(index, graph, pages):
    counts = {}

    def add(name, weight):
        n = (name or "").strip()
        if 1 < len(n) <= 60:
            counts[n] = counts.get(n, 0) + weight

    for url, p in pages.items():
        meta = p.get("meta") or {}
        add(meta.get("og:site_name"), 3)
        add(meta.get("application-name"), 2)
        title = p.get("title") or ""
        parts = [x.strip() for x in TITLE_SPLIT.split(title) if x.strip()]
        if len(parts) > 1:
            add(parts[-1], 2)
        for raw in p.get("jsonld_raw") or []:
            try:
                data = json.loads(raw)
            except Exception:
                continue
            stack = [data]
            while stack:
                cur = stack.pop()
                if isinstance(cur, list):
                    stack.extend(cur)
                elif isinstance(cur, dict):
                    t = cur.get("@type")
                    tl = t if isinstance(t, list) else [t]
                    if any(isinstance(x, str) and x in
                           ("Organization", "LocalBusiness", "Corporation", "WebSite", "Person")
                           for x in tl):
                        add(cur.get("name"), 5)
                    stack.extend(v for v in cur.values() if isinstance(v, (list, dict)))
    home = graph.get("home_url")
    if home and home in pages:
        t = (pages[home].get("title") or "")
        parts = [x.strip() for x in TITLE_SPLIT.split(t) if x.strip()]
        if parts:
            add(parts[0], 2)
            add(parts[-1], 2)
    ranked = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
    return ranked


def collect_identity_links(index, graph, pages):
    found = {}
    same_as = []
    for url, p in pages.items():
        for dom in p.get("external_domains") or []:
            base = dom.lower().split(":")[0]
            for known in IDENTITY_DOMAINS:
                if base == known or base.endswith("." + known):
                    found.setdefault(known, set()).add(url)
        for raw in p.get("jsonld_raw") or []:
            try:
                data = json.loads(raw)
            except Exception:
                continue
            stack = [data]
            while stack:
                cur = stack.pop()
                if isinstance(cur, list):
                    stack.extend(cur)
                elif isinstance(cur, dict):
                    sa = cur.get("sameAs")
                    if isinstance(sa, str):
                        same_as.append(sa)
                    elif isinstance(sa, list):
                        same_as.extend([s for s in sa if isinstance(s, str)])
                    stack.extend(v for v in cur.values() if isinstance(v, (list, dict)))

    # sameAs targets count as identity references even when the page never renders
    # them as a visible link - that is the whole point of the property.
    home = graph.get("home_url") or index.get("base_url")
    for sa in same_as:
        host = urlsplit(sa).netloc.lower().split(":")[0]
        for known in IDENTITY_DOMAINS:
            if host == known or host.endswith("." + known):
                found.setdefault(known, set()).add(home)
    return {k: sorted(v) for k, v in found.items()}, sorted(set(same_as))[:40]


# ---------------------------------------------------------------- checks
def check_identity(index, graph, pages, findings, ident, same_as, brands):
    home = graph.get("home_url")
    strong = {k: v for k, v in ident.items()
              if IDENTITY_DOMAINS[k] in ("encyclopedic", "knowledge graph",
                                         "company database", "company profile")}
    if not same_as:
        findings.append(finding(
            "no-sameas-identity-links",
            "The site never links itself to any other profile of the same brand",
            "high" if not ident else "medium", "trust", "D",
            "No sameAs property was found in any structured data across %d pages. "
            "Identity domains linked anywhere on the site: %s. Without an explicit "
            "link between this site and the brand's other profiles, a machine has "
            "nothing to join this entity to what the rest of the web says about it."
            % (len(pages), ", ".join(sorted(ident)) or "none"),
            "Add a sameAs array to the homepage's Organization JSON-LD listing every "
            "authoritative profile of the brand (LinkedIn, Wikidata/Wikipedia if it "
            "exists, Crunchbase, GitHub, the main social accounts, Google Business "
            "Profile).",
            urls=[home] if home else [], graph=graph,
            details="sameAs is the cheapest disambiguation signal that exists. It is "
                    "one JSON array and it turns 'a site called X' into 'the X that "
                    "is also this LinkedIn page and this Wikidata item'.",
            verification="Fetch the homepage, parse the Organization JSON-LD, confirm "
                         "sameAs lists live URLs that each resolve to the same brand.",
            data={"identity_domains_linked": sorted(ident)}))
    if not strong:
        findings.append(finding(
            "no-independent-entity-anchor",
            "Nothing anchors the brand to an independent record",
            "medium", "trust", "D",
            "No link to an encyclopedic or database record (Wikipedia, Wikidata, "
            "Crunchbase, LinkedIn company page) was found anywhere on the site. "
            "Identity references present: %s"
            % (", ".join("%s (%s)" % (d, IDENTITY_DOMAINS[d]) for d in sorted(ident))
               or "none"),
            "Establish and link at least one independent, structured record of the "
            "brand, then reference it with sameAs. Where the brand qualifies, a "
            "Wikidata item is the highest-leverage single item because so many "
            "systems resolve entities through it.",
            urls=[home] if home else [], graph=graph, confidence="medium"))

    if len(brands) > 1 and brands[0][1] and brands[1][1] >= max(2, brands[0][1] * 0.6):
        names = [b[0] for b in brands[:4]]
        findings.append(finding(
            "inconsistent-brand-naming",
            "The brand names itself inconsistently across its own pages",
            "medium", "trust", "D",
            "Competing brand strings appear with similar frequency in titles, "
            "og:site_name and structured data: %s. A machine matching this site to "
            "the rest of the web has to guess which string is the entity."
            % ", ".join("%r" % n for n in names),
            "Choose one canonical brand string and use it identically in <title> "
            "suffixes, og:site_name and schema.org name on every page.",
            urls=[home] if home else [], graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm these strings are genuinely "
                  "competing names for one entity rather than a brand plus a legal "
                  "entity name, a tagline, or distinct sub-brands."},
            data={"name_candidates": brands[:6]}))


def check_claims(index, graph, pages, findings):
    """Which of the questions people ask an assistant can this site actually answer
    from plain text?"""
    corpus = {k: [] for k in CLAIM_PATTERNS}
    for url, p in pages.items():
        text = (p.get("text") or "")
        if not text:
            continue
        for name, rx in CLAIM_PATTERNS.items():
            m = rx.search(text)
            if m:
                start = max(0, m.start() - 60)
                corpus[name].append((url, text[start:m.end() + 80].strip()))

    missing = [k for k, v in corpus.items() if not v]
    core_missing = [k for k in ("what_it_does", "founding_year", "location",
                                "contact") if k in missing]
    if core_missing:
        findings.append(finding(
            "key-facts-absent-from-text",
            "Basic facts about the brand are not stated in extractable text",
            "high" if len(core_missing) >= 3 else "medium", "trust", "B",
            "Across %d crawled pages, no plain-text statement was found for: %s. "
            "Facts that were found: %s. An assistant asked one of these questions has "
            "nothing on this site to quote and will answer from elsewhere, or not at "
            "all." % (len(pages), ", ".join(core_missing),
                      ", ".join(k for k, v in corpus.items() if v) or "none"),
            "Add a short, factual block - ideally on the About page and repeated in "
            "the footer or an Organization schema - that states each missing fact as "
            "a complete sentence: what the brand does, when it was founded, where it "
            "is based, and how to contact it.",
            urls=[graph.get("home_url")] if graph.get("home_url") else [], graph=graph,
            details="These are the questions assistants are actually asked about a "
                    "brand. A fact that exists only in a founder's head, a PDF, or a "
                    "graphic does not exist for retrieval.",
            verification="Search the served HTML of the About page for each fact as a "
                         "literal sentence.",
            data={"claims_found": {k: v[0][1][:200] for k, v in corpus.items() if v},
                  "claims_missing": missing}))

    pricing_pages = [u for u, p in pages.items()
                     if PRICING_HINT.search(u) or PRICING_HINT.search(p.get("title") or "")]
    priceless = [u for u in pricing_pages
                 if not CLAIM_PATTERNS["pricing"].search(pages[u].get("text") or "")]
    if priceless:
        findings.append(finding(
            "pricing-page-without-prices",
            "The pricing page contains no price",
            "high", "trust", "B",
            "%d page(s) present themselves as pricing/plans but contain no currency "
            "amount in the served text: %s. 'How much does X cost' is one of the most "
            "common questions asked about a brand."
            % (len(priceless), ", ".join(priceless[:3])),
            "State at least an entry price or a price range as text on the pricing "
            "page, and mirror it in Product/Offer structured data. If pricing is "
            "genuinely bespoke, say so in a sentence - that is still an answer.",
            urls=priceless, graph=graph,
            gate={"requires_agent_confirmation": "Confirm the page is a pricing page "
                  "and that prices are absent from the served text (not merely "
                  "loaded by script or shown in an image)."}))
    return corpus


def check_freshness(index, graph, pages, findings):
    stale_copyright, no_dates, old_dates = [], [], []
    newest_year_seen = 0
    for url, p in pages.items():
        years = []
        for c in p.get("copyright_strings") or []:
            years += [int(y) for y in re.findall(r"(?:19|20)\d{2}", c)]
        if years and max(years) < NOW_YEAR - 1:
            stale_copyright.append((url, max(years)))
        iso = p.get("iso_dates") or []
        tags = p.get("time_tags") or []
        all_dates = iso + [t[:10] for t in tags if re.match(r"\d{4}-\d{2}-\d{2}", t)]
        if all_dates:
            try:
                newest_year_seen = max(newest_year_seen,
                                       max(int(d[:4]) for d in all_dates))
            except ValueError:
                pass
        # A section index (/blog, /press) is not an article and legitimately
        # carries no date; only pages BELOW a section are treated as articles.
        path_depth = len([x for x in urlsplit(url).path.split("/") if x])
        is_article = bool(ARTICLE_HINT.search(url)) and path_depth >= 2
        text = p.get("text") or ""
        if is_article and not all_dates and not DATE_HINT.search(text):
            no_dates.append(url)
        if all_dates:
            try:
                newest = max(int(d[:4]) for d in all_dates)
                if newest <= NOW_YEAR - 3:
                    old_dates.append((url, newest))
            except ValueError:
                pass

    if stale_copyright:
        worst = min(y for _, y in stale_copyright)
        findings.append(finding(
            "stale-copyright-year",
            "The site's own footer says it has not been touched in years",
            "medium", "trust", "D",
            "%d page(s) show a copyright year of %d or earlier (current year %d). "
            "Examples: %s. A stale footer year is a cheap, widely-used staleness "
            "signal and it is visible on every page."
            % (len(stale_copyright), worst, NOW_YEAR,
               ", ".join("%s (%d)" % (u, y) for u, y in stale_copyright[:3])),
            "Make the footer year dynamic, and - more importantly - confirm the "
            "content behind it is still accurate, since the year is only a proxy for "
            "the real question.",
            urls=[u for u, _ in stale_copyright], graph=graph,
            data={"years": dict(stale_copyright[:20])}))

    if no_dates:
        findings.append(finding(
            "undated-content",
            "Article-style pages carry no visible date",
            "medium", "trust", "D",
            "%d page(s) under blog/news/article paths show no publication or update "
            "date in text, <time> elements or structured data: %s. Undated content "
            "cannot be weighed for freshness, so it tends to lose to dated content "
            "that says the same thing."
            % (len(no_dates), ", ".join(no_dates[:4])),
            "Show a visible published (and, where relevant, updated) date on every "
            "article, and mirror it as datePublished/dateModified in Article JSON-LD.",
            urls=no_dates, graph=graph))

    if old_dates and len(old_dates) >= max(2, len(pages) * 0.25):
        findings.append(finding(
            "content-appears-abandoned",
            "The most recent dated content is years old",
            "medium", "trust", "D",
            "%d page(s) carry dates no newer than %d, and the newest date found "
            "anywhere on the crawled site is %s."
            % (len(old_dates), max(y for _, y in old_dates),
               newest_year_seen or "none"),
            "Refresh or explicitly re-date the pages that still matter, and retire or "
            "clearly archive the ones that do not.",
            urls=[u for u, _ in old_dates], graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm this content is meant to be "
                  "current rather than a deliberate archive, changelog or history "
                  "section."}))


def check_corroboration_trail(index, graph, pages, findings, ident):
    ext_domains = set()
    for p in pages.values():
        for d in p.get("external_domains") or []:
            ext_domains.add(d.lower())
    non_identity = {d for d in ext_domains
                    if not any(d == k or d.endswith("." + k) for k in IDENTITY_DOMAINS)}
    press_pages = [u for u in pages if PRESS_HINT.search(u)]

    if len(non_identity) <= 2 and not press_pages:
        findings.append(finding(
            "no-outbound-corroboration-trail",
            "The site is the only place its claims appear",
            "medium", "trust", "D",
            "The crawled pages link out to %d non-social external domain(s) and no "
            "press/news/coverage section was found. Nothing on the site points at an "
            "independent source that repeats any of its claims."
            % len(non_identity),
            "Build and surface a corroboration trail: a press/coverage page linking "
            "to third-party write-ups, citations of the studies or data you quote, "
            "customer stories hosted elsewhere, and profiles on the directories that "
            "matter in your category.",
            urls=[graph.get("home_url")] if graph.get("home_url") else [], graph=graph,
            details="Machines treat a claim repeated across independent domains as "
                    "more reliable than a claim that lives in exactly one place. A "
                    "brand with no external footprint is fragile even when everything "
                    "it says is true.",
            data={"external_domains_sample": sorted(non_identity)[:20]}))


# ---------------------------------------------------------------- agent tasks
def build_agent_tasks(index, graph, pages, brands, ident, same_as, claims):
    top = [u for u in graph["budget"]["deep_check_urls"][:8] if u in pages]
    tasks = [{
        "task_id": "%s:claim-extraction:01" % SKILL,
        "type": "claim_extraction",
        "instruction": (
            "From the page excerpts below, extract the 5-8 checkable claims this "
            "brand makes about itself that an assistant would be asked to repeat "
            "(what it does, founding year, location, size, pricing, notable "
            "customers, certifications, awards). Quote each claim verbatim and give "
            "the URL it came from. Extract ONLY claims that appear in the text "
            "below - never fill a gap from prior knowledge. If a claim type is "
            "absent, record it as absent."
        ),
        "payload": {
            "brand_candidates": [b[0] for b in brands[:5]],
            "pattern_matches": {k: v[0][1][:240] for k, v in claims.items() if v},
            "pages": [{"url": u, "title": pages[u].get("title"),
                       "excerpt": (pages[u].get("text") or "")[:1400]} for u in top],
        },
        "emit": {"produces": "claims[] used by the corroboration task below"},
    }, {
        "task_id": "%s:corroboration:01" % SKILL,
        "type": "corroboration_check",
        "requires_tool": "web_search (optional)",
        "instruction": (
            "For each claim extracted above, check whether independent sources state "
            "the same thing. If you have a web-search or browsing tool: search for "
            "the claim, count how many DISTINCT domains that are not owned by this "
            "brand state it, and note any source that contradicts it. If you have no "
            "such tool: do not guess. Instead mark every claim "
            "'corroboration_unverified' and lower the confidence of any finding you "
            "raise from it to 'low', saying explicitly in the evidence that off-site "
            "verification was not available in this run."
        ),
        "emit": {
            "finding_key": "claim-uncorroborated | claim-contradicted",
            "when": "a load-bearing claim appears on no independent domain, or an "
                    "independent source states something different",
            "severity_base": "medium",
            "category": "trust",
            "mechanism": "D",
            "evidence_requirement": "name the domains checked and what each said; "
                                    "never assert a source exists without having "
                                    "fetched it",
        },
    }, {
        "task_id": "%s:entity-ambiguity:01" % SKILL,
        "type": "entity_ambiguity_review",
        "requires_tool": "web_search (optional)",
        "instruction": (
            "Judge how confusable this brand name is: is it a common word or phrase, "
            "does it collide with a better-known company, product, place or person, "
            "and do the site's own signals (sameAs links, distinctive descriptor near "
            "the name, category words in titles) do enough to separate it? Use search "
            "if available to check what the name actually returns. Raise a finding "
            "only if there is a concrete collision or a concrete missing "
            "disambiguation signal - not merely because the name is short."
        ),
        "payload": {
            "brand_candidates": [b[0] for b in brands[:5]],
            "identity_links": ident,
            "same_as": same_as,
            "home_title": (pages.get(graph.get("home_url")) or {}).get("title"),
            "home_excerpt": ((pages.get(graph.get("home_url")) or {}).get("text") or "")[:800],
        },
        "emit": {
            "finding_key": "entity-ambiguity-risk",
            "severity_base": "medium",
            "category": "trust",
            "mechanism": "D",
        },
    }, {
        "task_id": "%s:sameas-verification:01" % SKILL,
        "type": "identity_link_verification",
        "requires_tool": "web_search or fetch (optional)",
        "instruction": (
            "For each sameAs / identity URL listed, confirm it resolves and describes "
            "the SAME entity as this site (same name, same description, not a "
            "namesake or a dead profile). Report any link that is broken, abandoned "
            "(no activity for years) or points at a different entity. Skip this task "
            "and say so if you cannot fetch external URLs."
        ),
        "payload": {"same_as": same_as, "identity_domains": ident},
        "emit": {
            "finding_key": "identity-link-broken-or-mismatched",
            "severity_base": "medium", "category": "trust", "mechanism": "D",
        },
    }]
    return tasks


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    index, graph, pages = load_workdir(args.workdir)
    findings, proactive = [], []

    notes = []
    challenged = challenge_urls(pages)
    share = len(challenged) / max(1, len(pages))
    pages = {u: p for u, p in pages.items()
             if u not in challenged and (p.get("status") or 200) < 400}
    brands = brand_candidates(index, graph, pages)
    ident, same_as = collect_identity_links(index, graph, pages)
    claims = {k: [] for k in CLAIM_PATTERNS}
    walled = share >= 0.4
    if challenged:
        notes.append("%d anti-bot challenge page(s) were excluded from these checks."
                     % len(challenged))
    if walled:
        notes.append("No trust checks ran: %.0f%% of fetched pages are anti-bot "
                     "challenge pages, so the crawled text is not this site's "
                     "content. crawl-render-audit reports the wall itself."
                     % (share * 100))
    if pages and not walled:
        check_identity(index, graph, pages, findings, ident, same_as, brands)
        claims = check_claims(index, graph, pages, findings)
        check_freshness(index, graph, pages, findings)
        check_corroboration_trail(index, graph, pages, findings, ident)
    elif not pages:
        notes.append("No trust checks ran: the crawl returned no readable page, so "
                     "there is no on-site text to assess. Fix reachability first.")

    proactive.append({
        "key": "publish-a-facts-page",
        "skill": SKILL,
        "title": "Publish a single canonical 'facts about us' page",
        "rationale": "One page that states the brand's name, founding year, location, "
                     "leadership, scale, pricing shape and one-line description as "
                     "plain sentences gives every retrieval system a single, "
                     "unambiguous source to lift from - and gives journalists and "
                     "directories something to copy accurately, which is how "
                     "corroboration gets built in the first place.",
        "priority": "medium", "effort": "low",
    })
    proactive.append({
        "key": "seed-independent-records",
        "skill": SKILL,
        "title": "Seed and maintain independent records of the brand",
        "rationale": "Corroboration cannot be created on your own domain. Claiming "
                     "and keeping current the profiles that matter in the category "
                     "(Wikidata where eligible, LinkedIn, industry directories, app "
                     "or marketplace listings) is what turns a single-source claim "
                     "into a repeated one.",
        "priority": "medium", "effort": "medium",
    })

    out = {
        "skill": SKILL, "version": VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "site": index["base_url"], "pages_analysed": len(pages),
        "findings": findings,
        "agent_review": build_agent_tasks(index, graph, pages, brands, ident,
                                          same_as, claims),
        "proactive": proactive,
        "metrics": {
            "brand_candidates": brands[:6],
            "identity_domains_linked": sorted(ident),
            "same_as_count": len(same_as),
            "claim_types_found": sorted(k for k, v in claims.items() if v),
            "claim_types_missing": sorted(k for k, v in claims.items() if not v),
        },
        "notes": notes,
    }
    payload = json.dumps(out, indent=2, ensure_ascii=False)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(payload)
        print("%s: %d findings, %d agent tasks -> %s"
              % (SKILL, len(findings), len(out["agent_review"]), args.out))
    else:
        print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
