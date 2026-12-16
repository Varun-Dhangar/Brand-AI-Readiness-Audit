#!/usr/bin/env python3
"""
crawl-render-audit / audit.py

Off-site DISCOVERABILITY checks: can a machine reach the page, render it, read
it, and lift a clean fact out of it?  (Appendix mechanisms A, B and C.)

Pure offline analyser. It performs NO network access: it reads the evidence
that site-graph-pagerank already collected in --workdir. Every finding it emits
carries the numbers it was derived from, and every finding that would be a false
positive on some site shapes carries a `gate` that the executing agent resolves
before the finding is allowed into the report.

Usage:
    python3 audit.py --workdir ./_audit --out ./_audit/findings/crawl-render.json
"""
import argparse
import json
import os
import re
import sys
import time

SKILL = "crawl-render-audit"
VERSION = "1.0.0"

AI_ASSISTANT_AGENTS = [
    "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-User",
    "Claude-SearchBot", "anthropic-ai", "PerplexityBot", "Perplexity-User",
    "Google-Extended", "Applebot-Extended", "CCBot", "meta-externalagent",
    "cohere-ai", "YouBot", "Amazonbot",
]
SEARCH_AGENTS = ["Googlebot", "Bingbot"]

MAXSNIPPET0_RE = re.compile(r"max-snippet\s*:\s*0", re.I)

# JSON-LD types that carry answerable facts, and the fields assistants lean on.
REQUIRED_LD_FIELDS = {
    "Organization": ["name", "url"],
    "LocalBusiness": ["name", "address"],
    "Product": ["name", "offers"],
    "Offer": ["price", "priceCurrency"],
    "Article": ["headline", "datePublished"],
    "BlogPosting": ["headline", "datePublished"],
    "NewsArticle": ["headline", "datePublished"],
    "FAQPage": ["mainEntity"],
    "WebSite": ["name", "url"],
    "BreadcrumbList": ["itemListElement"],
    "Event": ["name", "startDate"],
    "Person": ["name"],
    "SoftwareApplication": ["name", "applicationCategory"],
}


# ---------------------------------------------------------------- workdir I/O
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
        "key": key,
        "skill": SKILL,
        "title": title,
        "severity_base": severity,
        "category": category,
        "mechanism": mechanism,
        "evidence": evidence,
        "detection": detection,
        "confidence": confidence,
        "affected_urls": sorted(urls or [])[:25],
        "affected_count": len(urls or []),
        "pagerank_mass_affected": pr_mass(urls or [], graph) if graph else 0.0,
        "suggested_action": {
            "summary": action,
            "priority": priority or severity,
            "details": details or "",
            "verification": verification or "",
        },
    }
    if gate:
        f["gate"] = gate
    if data:
        f["data"] = data
    return f


def top_pages(graph, n=None):
    urls = graph["budget"]["deep_check_urls"] if n is None else graph["ranking"][:n]
    return [u for u in urls if u in graph["nodes"]]


# ---------------------------------------------------------------- checks
CHALLENGE_RE = re.compile(
    r"(just a moment|checking your browser|client challenge|verify (that )?you are "
    r"(a )?human|are you a robot|enable javascript and cookies|attention required|"
    r"access denied|ddos protection|browser verification|cf-browser-verification|"
    r"captcha|unusual traffic|request blocked|security check|please wait while we)",
    re.I)


def challenge_urls(pages):
    out = set()
    for url, p in pages.items():
        blob = " ".join([(p.get("title") or ""), (p.get("text") or "")[:2000]])
        status = p.get("status") or 200
        if CHALLENGE_RE.search(blob) or (status in (403, 429, 503)
                                         and p.get("word_count", 0) < 150):
            out.add(url)
    return out


def check_bot_wall(index, graph, pages, findings):
    """
    The single most complete way to be invisible to an AI assistant: serve a bot
    challenge or block page to anything that is not a full browser. The site looks
    perfect to its owner and returns nothing to every retrieval agent.

    Detected here rather than assumed, because every other page-level measurement
    taken behind such a wall describes the challenge page, not the site - so when
    this fires, the page-level checks are suppressed instead of emitting a cascade
    of false findings about missing H1s and absent structured data.
    """
    challenged = sorted(challenge_urls(pages))
    blocked_statuses = [u for u, r in index["pages"].items()
                        if r.get("status") in (403, 429, 503)]
    if not challenged and len(blocked_statuses) < max(2, 0.4 * len(index["pages"])):
        return False

    share = len(challenged) / max(1, len(pages))
    mass = pr_mass(challenged, graph)
    severe = share >= 0.4 or graph.get("home_url") in challenged
    findings.append(finding(
        "bot-wall-served-to-agents",
        "The site serves a bot challenge instead of content",
        "critical" if severe else "high", "discoverability", "A",
        "%d of %d fetched pages returned an anti-bot challenge or block page rather "
        "than the real content (%.0f%% of pages, %.0f%% of internal PageRank). "
        "Examples: %s. Requests came from a plain, honest, robots-respecting client "
        "with no unusual behaviour - which is exactly what an assistant's retrieval "
        "agent looks like."
        % (len(challenged), len(pages), share * 100, mass * 100,
           ", ".join(challenged[:3])),
        "Allow known assistant and search retrieval agents through the bot "
        "protection, or serve them the plain HTML instead of the challenge. Bot "
        "protection tuned to block everything that is not a browser makes the brand "
        "unquotable no matter how good the content is.",
        urls=challenged or blocked_statuses, graph=graph,
        details="Check the WAF/CDN rule set (Cloudflare 'Bot Fight Mode' and similar "
                "are the usual cause), and allowlist the retrieval user-agents the "
                "brand wants to be cited by. Verify with a plain curl, not a browser: "
                "a browser passes the challenge and hides the problem.",
        verification="curl -sS -A 'Mozilla/5.0 (compatible; TestAgent/1.0)' <url> | "
                     "head -40 and confirm the real page content appears, not a "
                     "challenge or block page.",
        data={"challenge_pages": challenged[:20],
              "blocked_statuses": blocked_statuses[:20]}))
    return severe


def check_reachability(index, graph, pages, findings):
    """Nothing else can be said about a site that would not answer."""
    if pages:
        return False
    errs = index.get("errors") or []
    statuses = sorted({r.get("status") for r in index["pages"].values()})
    kinds = sorted({e["error"].split(":")[0] for e in errs})[:5]
    findings.append(finding(
        "site-unfetchable",
        "The site returned no readable page to a plain HTTP request",
        "critical", "discoverability", "A",
        "%d URL(s) were requested and none returned readable HTML. Response statuses "
        "seen: %s. Transport errors seen: %s. Whatever a browser shows, an automated "
        "reader gets nothing here."
        % (len(index["pages"]), ", ".join(str(s) for s in statuses) or "none",
           ", ".join(kinds) or "none"),
        "Establish why a plain request fails: a bot filter or WAF rejecting unknown "
        "user-agents, a redirect loop, a TLS/certificate problem, geo-blocking, or a "
        "server error. Until a plain GET returns HTML, no assistant can read, quote "
        "or cite this site at all.",
        urls=[index["base_url"]], graph=graph,
        details="Common causes in order of likelihood: bot protection that "
                "challenges non-browser user-agents; Cloudflare or similar returning "
                "403 to unknown agents; requiring cookies or JavaScript before "
                "serving any HTML; hostname resolving but the canonical host "
                "differing (www vs apex).",
        verification="curl -sSI <url> from a plain client and confirm a 200 with "
                     "Content-Type: text/html.",
        data={"errors": errs[:5]}))
    return True


def check_robots(index, graph, findings, notes):
    robots = index["robots"]
    rules = robots.get("agent_rules", {})
    if not robots.get("fetched"):
        notes.append("robots.txt not served (status %s) - treated as 'allow all', "
                     "which is correct behaviour, not a defect."
                     % robots.get("status"))
    if robots.get("blocks_all"):
        findings.append(finding(
            "robots-blocks-all-crawlers",
            "robots.txt blocks all crawlers from the whole site",
            "critical", "discoverability", "A",
            "robots.txt at %s returns a rule set where User-agent: * cannot fetch '/'. "
            "Nothing on this site can be crawled, indexed or cited by any automated "
            "reader." % robots.get("url"),
            "Remove the site-wide Disallow: / for User-agent: * and restrict "
            "disallow rules to genuinely private paths (cart, checkout, admin, "
            "internal search results).",
            urls=[index["base_url"]], graph=graph,
            details="Excerpt:\n%s" % robots.get("raw_excerpt", "")[:500],
            verification="Re-fetch /robots.txt and confirm User-agent: * has no "
                         "Disallow: / line; then confirm a known page returns 200 to "
                         "a plain GET.",
        ))

    blocked_ai = [a for a in AI_ASSISTANT_AGENTS
                  if a in rules and not rules[a]["can_fetch_root"]]
    blocked_search = [a for a in SEARCH_AGENTS
                      if a in rules and not rules[a]["can_fetch_root"]]
    if blocked_ai and not robots.get("blocks_all"):
        sev = "critical" if len(blocked_ai) >= 4 else "high"
        findings.append(finding(
            "robots-blocks-ai-assistants",
            "robots.txt blocks the crawlers AI assistants use",
            sev, "discoverability", "A",
            "robots.txt explicitly disallows %d AI/assistant user-agents at the site "
            "root: %s. Assistants that honour these rules cannot fetch this site, so "
            "it can never be quoted or cited by them, however good the content is."
            % (len(blocked_ai), ", ".join(blocked_ai)),
            "Decide this deliberately: if the brand wants to be cited by AI "
            "assistants, allow the retrieval agents (%s) while keeping any "
            "training-only agents blocked if that is the policy."
            % ", ".join(blocked_ai[:6]),
            urls=[index["base_url"]], graph=graph,
            details="Blocking a retrieval agent (OAI-SearchBot, ChatGPT-User, "
                    "Claude-User, PerplexityBot) removes the brand from live answers. "
                    "Blocking a training agent (GPTBot, CCBot, Google-Extended) only "
                    "affects model training. These are different decisions and are "
                    "often conflated in one careless rule.",
            verification="Re-read robots.txt and confirm each retrieval agent you "
                         "intend to allow has no Disallow: / rule.",
            data={"blocked_agents": blocked_ai},
        ))
    if blocked_search:
        findings.append(finding(
            "robots-blocks-search-engines",
            "robots.txt blocks mainstream search crawlers",
            "critical", "discoverability", "A",
            "Search crawlers disallowed at root: %s. Assistants that answer from a "
            "search index inherit this exclusion." % ", ".join(blocked_search),
            "Remove the Disallow: / rules for %s." % ", ".join(blocked_search),
            urls=[index["base_url"]], graph=graph,
        ))

    blocked_paths = index.get("blocked_by_robots") or []
    legit = re.compile(r"/(admin|login|cart|checkout|account|wp-admin|search|"
                       r"api|cgi-bin|private|internal)(/|$)", re.I)
    suspicious = [u for u in blocked_paths if not legit.search(u)]
    if len(suspicious) >= 3:
        findings.append(finding(
            "robots-blocks-content-paths",
            "robots.txt blocks content paths a reader would need",
            "high", "discoverability", "A",
            "%d discovered URLs were skipped because robots.txt disallows them, and "
            "they do not look like private areas. Examples: %s"
            % (len(suspicious), ", ".join(suspicious[:5])),
            "Review the Disallow rules covering these paths and narrow them to the "
            "genuinely private sections.",
            urls=suspicious[:25], graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm these paths hold public, "
                  "reader-facing content rather than private or duplicate areas."},
        ))


def check_meta_robots(index, graph, pages, findings):
    noindex, nosnippet = [], []
    for url, p in pages.items():
        directives = " ".join([
            (p.get("meta", {}) or {}).get("robots", ""),
            (p.get("meta", {}) or {}).get("googlebot", ""),
            (p.get("headers", {}) or {}).get("X-Robots-Tag", ""),
        ])
        if not directives.strip():
            continue
        if re.search(r"\bnoindex\b|\bnone\b", directives, re.I):
            noindex.append(url)
        if re.search(r"\bnosnippet\b|\bnoarchive\b", directives, re.I) or \
                MAXSNIPPET0_RE.search(directives):
            nosnippet.append(url)
    if noindex:
        findings.append(finding(
            "pages-marked-noindex",
            "Pages tell machines not to index them",
            "high" if pr_mass(noindex, graph) > 0.10 else "medium",
            "discoverability", "A",
            "%d crawled page(s) carry a noindex directive (meta robots or "
            "X-Robots-Tag), carrying %.1f%% of the site's internal PageRank: %s"
            % (len(noindex), pr_mass(noindex, graph) * 100,
               ", ".join(noindex[:4])),
            "Remove noindex from pages that are meant to be found. Keep it only on "
            "thin, duplicate or private pages.",
            urls=noindex, graph=graph,
            verification="Re-fetch each URL and confirm no noindex appears in the "
                         "meta robots tag or the X-Robots-Tag response header.",
        ))
    if nosnippet:
        findings.append(finding(
            "pages-block-snippets",
            "Pages forbid the snippet an assistant would quote",
            "high", "discoverability", "B",
            "%d page(s) set nosnippet / noarchive / max-snippet:0: %s. The page may "
            "be indexed, but no assistant may show a quotable extract from it, which "
            "is exactly the unit of text that gets cited."
            % (len(nosnippet), ", ".join(nosnippet[:4])),
            "Drop nosnippet / max-snippet:0 on public marketing and documentation "
            "pages; a page that cannot be quoted is rarely chosen as a source.",
            urls=nosnippet, graph=graph,
        ))


def check_render_gap(index, graph, pages, findings, args):
    """A page whose meaning only exists after JavaScript runs is invisible to a
    reader that does not execute JavaScript - which is most retrieval agents."""
    gap, near_gap = [], []
    for url, p in pages.items():
        words = p.get("word_count", 0)
        shell = p.get("app_shell_markers") or []
        blob = p.get("state_blob")
        html_bytes = max(1, p.get("html_bytes", 1))
        text_ratio = (p.get("text_chars", 0) / html_bytes)
        ext_scripts = (p.get("scripts") or {}).get("external", 0)
        signals = []
        if words < args.thin_words:
            signals.append("only %d words of text in the served HTML" % words)
        if shell:
            signals.append("empty app shell markers: %s" % ",".join(shell[:3]))
        if blob:
            signals.append("page state present as a JSON blob rather than as text")
        if text_ratio < 0.05:
            signals.append("text is %.1f%% of the served bytes" % (text_ratio * 100))
        if ext_scripts >= 5:
            signals.append("%d external scripts" % ext_scripts)
        strong = (words < args.thin_words) and (bool(shell) or bool(blob)
                                                or text_ratio < 0.03)
        if strong:
            gap.append((url, signals))
        elif words < args.thin_words and p.get("noscript_chars", 0) < 50:
            near_gap.append((url, signals))

    if gap:
        urls = [u for u, _ in gap]
        mass = pr_mass(urls, graph)
        sev = "critical" if mass > 0.30 else ("high" if mass > 0.10 else "medium")
        sample = "; ".join("%s (%s)" % (u, ", ".join(s[:2])) for u, s in gap[:3])
        findings.append(finding(
            "js-render-gap",
            "Page content only exists after JavaScript runs",
            sev, "discoverability", "C",
            "%d of %d crawled pages return almost no readable text in the HTML the "
            "server actually sends, while carrying client-side app markers. These "
            "pages hold %.1f%% of the site's internal PageRank. Examples: %s"
            % (len(gap), len(pages), mass * 100, sample),
            "Server-render (or pre-render) the primary content of these pages so the "
            "served HTML already contains the headline, the description and the key "
            "facts. A static HTML snapshot for crawlers is enough; the interactive "
            "app can hydrate on top of it.",
            urls=urls, graph=graph,
            details="Retrieval agents fetch HTML and mostly do not execute "
                    "JavaScript. Anything assembled in the browser is invisible to "
                    "them even though it looks fine to a human.",
            verification="curl -s <url> | wc -c, then check the visible facts appear "
                         "in that raw output rather than only in the rendered page.",
        ))
    if near_gap:
        urls = [u for u, _ in near_gap]
        findings.append(finding(
            "thin-served-text",
            "Pages serve very little readable text",
            "medium", "discoverability", "C",
            "%d page(s) serve under %d words of extractable text with no <noscript> "
            "fallback: %s" % (len(urls), args.thin_words, ", ".join(urls[:4])),
            "Add real prose to these pages - at minimum a sentence that states what "
            "the page is about in plain, quotable language.",
            urls=urls, graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm these pages are meant to "
                  "carry content (not a login, redirect or utility page)."},
        ))


def _iter_ld_objects(obj):
    if isinstance(obj, list):
        for item in obj:
            yield from _iter_ld_objects(item)
    elif isinstance(obj, dict):
        yield obj
        for key in ("@graph", "mainEntity", "itemListElement", "hasPart"):
            if key in obj:
                yield from _iter_ld_objects(obj[key])


def check_structured_data(index, graph, pages, findings):
    with_ld, invalid, types_seen, missing_fields = [], [], {}, []
    for url, p in pages.items():
        blocks = p.get("jsonld_raw") or []
        if not blocks:
            continue
        ok_any = False
        for raw in blocks:
            try:
                data = json.loads(raw)
            except Exception as e:
                invalid.append((url, str(e)[:120]))
                continue
            ok_any = True
            for obj in _iter_ld_objects(data):
                t = obj.get("@type")
                tlist = t if isinstance(t, list) else [t]
                for tt in tlist:
                    if not isinstance(tt, str):
                        continue
                    types_seen[tt] = types_seen.get(tt, 0) + 1
                    req = REQUIRED_LD_FIELDS.get(tt)
                    if req:
                        miss = [f for f in req if not obj.get(f)]
                        if miss:
                            missing_fields.append((url, tt, miss))
        if ok_any:
            with_ld.append(url)

    total = max(1, len(pages))
    coverage = len(with_ld) / total
    covered_mass = pr_mass(with_ld, graph)

    if not with_ld and not invalid:
        findings.append(finding(
            "structured-data-absent",
            "No structured data anywhere on the site",
            "high", "discoverability", "C",
            "0 of %d crawled pages contain a JSON-LD block (microdata present on %d "
            "pages). Nothing on the site states, in machine-readable form, what the "
            "organisation is, what it sells, or what any page represents."
            % (len(pages), sum(1 for p in pages.values() if p.get("microdata"))),
            "Add schema.org JSON-LD: an Organization (or LocalBusiness) block with "
            "name, url, logo, description and sameAs on the homepage, plus the "
            "page-type schema that matches each template (Product/Offer, Article, "
            "FAQPage, BreadcrumbList).",
            urls=top_pages(graph)[:10], graph=graph,
            details="Structured data is the one place a machine can read a fact "
                    "without having to infer it from prose. Its absence does not make "
                    "a site invisible, but it removes every unambiguous signal about "
                    "identity, price and freshness.",
            verification="Paste each template's URL into a schema validator and "
                         "confirm the expected type parses with no errors.",
        ))
    elif with_ld and coverage < 0.5:
        uncovered = [u for u in pages if u not in with_ld]
        findings.append(finding(
            "structured-data-partial",
            "Structured data covers only part of the site",
            "medium", "discoverability", "C",
            "%d of %d crawled pages (%.0f%%) carry JSON-LD, and the pages that have "
            "it hold %.1f%% of internal PageRank. Types found: %s"
            % (len(with_ld), len(pages), coverage * 100, covered_mass * 100,
               ", ".join("%s x%d" % (k, v) for k, v in sorted(types_seen.items())[:8])
               or "none"),
            "Extend the JSON-LD to every page template, prioritising the "
            "highest-PageRank pages that currently have none.",
            urls=uncovered, graph=graph,
            data={"types_seen": types_seen},
        ))

    if invalid:
        none_valid = not with_ld
        findings.append(finding(
            "structured-data-invalid",
            "Structured data is present but does not parse",
            "high", "discoverability", "C",
            "%d JSON-LD block(s) fail to parse and are therefore silently ignored by "
            "every consumer. First failure: %s -> %s.%s"
            % (len(invalid), invalid[0][0], invalid[0][1],
               " No page on the site carries a single valid JSON-LD block, so the "
               "site currently has no machine-readable description of itself at all."
               if none_valid else ""),
            "Fix the malformed JSON-LD blocks. Invalid markup is worse than none: it "
            "looks correct in the source and is discarded without any warning.",
            urls=[u for u, _ in invalid], graph=graph,
            data={"parse_errors": invalid[:10]},
            verification="Run each block through a JSON parser, then a schema.org "
                         "validator.",
        ))

    if missing_fields:
        by_type = {}
        for url, t, miss in missing_fields:
            by_type.setdefault(t, set()).update(miss)
        findings.append(finding(
            "structured-data-incomplete",
            "Structured data is missing the fields that answer questions",
            "medium", "discoverability", "C",
            "%d block(s) parse but omit required fields: %s"
            % (len(missing_fields),
               "; ".join("%s missing %s" % (t, ", ".join(sorted(f)))
                         for t, f in sorted(by_type.items())[:6])),
            "Populate the missing fields. An Offer without price, or an Article "
            "without datePublished, gives an assistant nothing to state.",
            urls=[u for u, _, _ in missing_fields], graph=graph,
            data={"missing_by_type": {k: sorted(v) for k, v in by_type.items()}},
        ))

    home = graph.get("home_url")
    home_types = set()
    if home and home in pages:
        for raw in pages[home].get("jsonld_raw") or []:
            try:
                for obj in _iter_ld_objects(json.loads(raw)):
                    t = obj.get("@type")
                    for tt in (t if isinstance(t, list) else [t]):
                        if isinstance(tt, str):
                            home_types.add(tt)
            except Exception:
                pass
    identity_types = {"Organization", "LocalBusiness", "Corporation", "NGO",
                      "EducationalOrganization", "Person", "WebSite"}
    if home and not (home_types & identity_types):
        findings.append(finding(
            "no-identity-schema-on-homepage",
            "The homepage never declares what the organisation is",
            "medium", "discoverability", "C",
            "The homepage (%s) carries no Organization / LocalBusiness / Person / "
            "WebSite JSON-LD. Types found there: %s"
            % (home, ", ".join(sorted(home_types)) or "none"),
            "Add an Organization (or Person, for a personal brand) JSON-LD block to "
            "the homepage with name, url, logo, description and sameAs links to the "
            "brand's other authoritative profiles.",
            urls=[home], graph=graph,
        ))
    return {"pages_with_jsonld": len(with_ld), "jsonld_coverage": round(coverage, 3),
            "jsonld_pagerank_coverage": covered_mass, "types_seen": types_seen}


def check_readability(index, graph, pages, findings):
    top = set(top_pages(graph))
    no_title, dup_titles, no_desc, no_lang, no_h1, thin_alt = [], {}, [], [], [], []
    for url, p in pages.items():
        title = (p.get("title") or "").strip()
        if not title:
            no_title.append(url)
        else:
            dup_titles.setdefault(title.lower(), []).append(url)
        meta = p.get("meta") or {}
        if not (meta.get("description") or meta.get("og:description")):
            no_desc.append(url)
        if not p.get("lang"):
            no_lang.append(url)
        if p.get("h1_count", 0) == 0:
            no_h1.append(url)
        imgs = p.get("images") or {}
        if imgs.get("count", 0) >= 5 and imgs.get("missing_alt", 0) / max(1, imgs["count"]) > 0.6 \
                and p.get("word_count", 0) < 250:
            thin_alt.append(url)

    if no_title:
        findings.append(finding(
            "missing-page-titles", "Pages have no title", "medium",
            "discoverability", "C",
            "%d page(s) serve an empty <title>: %s" % (len(no_title), ", ".join(no_title[:4])),
            "Give every page a unique, factual <title> that names the thing on the "
            "page and the brand.",
            urls=no_title, graph=graph))

    dups = {t: us for t, us in dup_titles.items() if len(us) > 1}
    if dups:
        n = sum(len(v) for v in dups.values())
        findings.append(finding(
            "duplicate-page-titles",
            "Different pages share the same title",
            "medium", "discoverability", "C",
            "%d pages share %d duplicated title(s). Example: %r appears on %s"
            % (n, len(dups), list(dups)[0][:60],
               ", ".join(list(dups.values())[0][:3])),
            "Make every title unique and descriptive. Identical titles make separate "
            "pages look like one page to a machine, so only one of them is kept.",
            urls=[u for us in dups.values() for u in us], graph=graph))

    if len(no_desc) > len(pages) * 0.5:
        findings.append(finding(
            "missing-meta-descriptions",
            "Most pages have no summary sentence for machines",
            "medium", "discoverability", "B",
            "%d of %d pages have neither a meta description nor og:description."
            % (len(no_desc), len(pages)),
            "Write a one-sentence meta description per page that states plainly what "
            "the page contains - this is often the sentence a summariser reuses.",
            urls=no_desc, graph=graph))

    if len(no_lang) > len(pages) * 0.5:
        findings.append(finding(
            "missing-lang-attribute", "Pages do not declare their language",
            "low", "discoverability", "C",
            "%d of %d pages have no lang attribute on <html>." % (len(no_lang), len(pages)),
            "Set <html lang=\"...\"> so machines can route the content to the right "
            "language context.",
            urls=no_lang, graph=graph))

    high_no_h1 = [u for u in no_h1 if u in top]
    if high_no_h1:
        findings.append(finding(
            "missing-h1-on-key-pages",
            "Key pages have no H1",
            "medium", "discoverability", "C",
            "%d of the highest-PageRank pages have no <h1>: %s"
            % (len(high_no_h1), ", ".join(high_no_h1[:4])),
            "Add one H1 per page stating the page's subject in plain words.",
            urls=high_no_h1, graph=graph))

    if thin_alt:
        findings.append(finding(
            "facts-locked-in-images",
            "Information appears to live in images rather than text",
            "medium", "discoverability", "C",
            "%d page(s) are image-heavy with little text and mostly empty alt "
            "attributes: %s. Anything stated only inside an image is unreadable to a "
            "text-based agent." % (len(thin_alt), ", ".join(thin_alt[:4])),
            "Move the substance out of the graphics: restate specs, prices and claims "
            "as HTML text, and write real alt text for the images that remain.",
            urls=thin_alt, graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm the images on these pages "
                  "carry information (specs, prices, claims) rather than being "
                  "decorative."}))


def check_canonicalisation(index, graph, pages, findings):
    wk = index.get("well_known") or {}
    variants = wk.get("origin_variants") or {}
    split_hosts = []
    for label, v in variants.items():
        if v.get("status") == 200 and not v.get("redirects_to_canonical"):
            split_hosts.append("%s -> %s (200, no redirect)" % (v["url"], v.get("final_url")))
    if split_hosts:
        findings.append(finding(
            "duplicate-origins",
            "The site answers on more than one address without redirecting",
            "medium", "discoverability", "D",
            "These origin variants each return 200 without redirecting to the "
            "canonical host: %s. The same content living on two addresses splits "
            "every external signal between them." % "; ".join(split_hosts),
            "Pick one canonical origin (scheme + host) and 301-redirect all other "
            "variants to it; make sure rel=canonical agrees.",
            urls=[index["base_url"]], graph=graph))

    soft = wk.get("soft_404") or {}
    if soft.get("is_soft_404"):
        findings.append(finding(
            "soft-404s",
            "Missing pages return 200 instead of 404",
            "medium", "discoverability", "A",
            "A deliberately nonsensical URL (%s) returned HTTP 200 with %s bytes. "
            "Crawlers cannot tell real pages from missing ones, so crawl budget is "
            "spent on nothing and junk URLs enter the index."
            % (soft.get("probe_url"), soft.get("bytes")),
            "Return a real 404 status for URLs that do not exist (the friendly error "
            "page can stay - only the status code needs to change).",
            urls=[index["base_url"]], graph=graph))

    no_canon = [u for u in top_pages(graph) if not pages.get(u, {}).get("canonical")]
    off_domain = [u for u, p in pages.items()
                  if p.get("canonical") and
                  graph["nodes"].get(p["canonical"]) is None and
                  index["registrable_domain"] not in (p.get("canonical") or "")]
    if len(no_canon) >= max(3, len(top_pages(graph)) * 0.6):
        findings.append(finding(
            "missing-canonical-tags",
            "Key pages declare no canonical URL",
            "low", "discoverability", "D",
            "%d of the highest-PageRank pages have no rel=canonical."
            % len(no_canon),
            "Add a self-referencing rel=canonical to each page template so parameter "
            "and tracking variants consolidate onto one URL.",
            urls=no_canon, graph=graph))
    if off_domain:
        findings.append(finding(
            "canonical-points-off-site",
            "Pages hand their credit to another domain",
            "high", "discoverability", "D",
            "%d page(s) set rel=canonical to a URL outside this site: %s"
            % (len(off_domain), ", ".join(off_domain[:3])),
            "Correct the canonical tags to point at this site's own URLs unless the "
            "content is deliberately syndicated.",
            urls=off_domain, graph=graph))


def check_agent_surfaces(index, graph, pages, findings, proactive):
    wk = (index.get("well_known") or {}).get("files") or {}
    have_llms = (wk.get("/llms.txt", {}) or {}).get("status") == 200
    sitemap_ok = bool(index.get("sitemaps_read")) or \
        (wk.get("/sitemap.xml", {}) or {}).get("status") == 200

    if not sitemap_ok:
        findings.append(finding(
            "no-sitemap",
            "No XML sitemap is published",
            "medium", "discoverability", "A",
            "No sitemap was declared in robots.txt and /sitemap.xml did not return "
            "200 (status %s). Pages that are weakly linked internally then have no "
            "second route to discovery."
            % (wk.get("/sitemap.xml", {}) or {}).get("status"),
            "Publish an XML sitemap of the canonical URLs and reference it from "
            "robots.txt with a Sitemap: line.",
            urls=[index["base_url"]], graph=graph))

    if not have_llms:
        proactive.append({
            "key": "publish-llms-txt",
            "skill": SKILL,
            "title": "Publish an /llms.txt map for AI agents",
            "rationale": "No /llms.txt is served. It is an emerging, cheap convention: "
                         "a plain-text index of the pages and facts you want an agent "
                         "to use, in the format agents read most reliably. It costs "
                         "one file and gives retrieval agents a curated entry point "
                         "instead of leaving them to guess from navigation.",
            "priority": "low",
            "effort": "low",
        })
    proactive.append({
        "key": "quotable-fact-block",
        "skill": SKILL,
        "title": "Add a short, plainly-worded fact block to the highest-PageRank pages",
        "rationale": "Assistants quote the sentence that is easiest to lift. Two or "
                     "three declarative sentences near the top of %s - what the brand "
                     "is, what it sells, who it is for - give retrieval something "
                     "unambiguous to copy, whether or not any defect exists today."
                     % ", ".join(top_pages(graph)[:3]),
        "priority": "medium",
        "effort": "low",
    })


# ---------------------------------------------------------------- agent tasks
def build_agent_tasks(index, graph, pages, structured):
    """Judgement calls that a rule would get wrong on an unseen site."""
    tasks = []
    for i, url in enumerate(top_pages(graph)[:12], start=1):
        p = pages.get(url) or {}
        tasks.append({
            "task_id": "%s:quotability:%02d" % (SKILL, i),
            "type": "quotability_review",
            "url": url,
            "instruction": (
                "Read the served text below (this is what a machine sees before any "
                "JavaScript runs). Decide: (a) does it state, in one plain sentence, "
                "what this page/brand is - answer yes/no and quote the sentence if "
                "yes; (b) are the page's key facts (what it is, price, who it is for) "
                "present as sentences rather than implied by layout, images or "
                "marketing phrasing. Quote only text that appears below. If the text "
                "is empty or boilerplate, say so - do not infer content."
            ),
            "payload": {
                "title": p.get("title"),
                "h1": [h["text"] for h in (p.get("headings") or []) if h["level"] == 1][:3],
                "meta_description": (p.get("meta") or {}).get("description", "")[:300],
                "served_word_count": p.get("word_count"),
                "served_text_excerpt": (p.get("text") or "")[:1800],
            },
            "emit": {
                "finding_key": "facts-not-stated-plainly",
                "when": "the page does not state its subject and key facts in plain "
                        "sentences in the served text",
                "severity_base": "medium",
                "category": "discoverability",
                "mechanism": "B",
            },
        })
    tasks.append({
        "task_id": "%s:schema-fit:01" % SKILL,
        "type": "schema_fit_review",
        "instruction": (
            "Given the page types present on this site and the schema.org types "
            "actually found, decide which schema types are MISSING that this site's "
            "content would justify (e.g. Product/Offer for a shop, FAQPage where a "
            "FAQ exists, Article for posts, LocalBusiness for a physical business). "
            "Do not recommend a type unless the corresponding content exists on the "
            "site. Name the specific URLs that should carry each type."
        ),
        "payload": {
            "types_seen": structured.get("types_seen", {}),
            "jsonld_coverage": structured.get("jsonld_coverage"),
            "page_samples": [
                {"url": u, "title": (pages.get(u) or {}).get("title"),
                 "section": (pages.get(u) or {}).get("section"),
                 "excerpt": ((pages.get(u) or {}).get("text") or "")[:400]}
                for u in top_pages(graph)[:10]
            ],
        },
        "emit": {
            "finding_key": "schema-type-gap",
            "when": "content of a given type exists but the matching schema.org type "
                    "is absent",
            "severity_base": "medium",
            "category": "discoverability",
            "mechanism": "C",
        },
    })
    return tasks


# ---------------------------------------------------------------- main
def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", default=None)
    ap.add_argument("--thin-words", type=int, default=120)
    args = ap.parse_args(argv)

    index, graph, pages = load_workdir(args.workdir)
    findings, notes, proactive = [], [], []

    dead = check_reachability(index, graph, pages, findings)
    walled = check_bot_wall(index, graph, pages, findings) if not dead else False
    check_robots(index, graph, findings, notes)
    structured = {}
    challenged = challenge_urls(pages) if not dead else set()
    # Whatever a challenge page lacks (headings, schema, text) is a fact about the
    # challenge, not about the site. Measure only the pages that actually answered.
    clean = {u: p for u, p in pages.items()
             if u not in challenged and (p.get("status") or 200) < 400}
    if challenged and not walled:
        notes.append("%d page(s) returned an anti-bot challenge and were excluded "
                     "from the page-level measurements below, so those numbers "
                     "describe the pages that did answer."
                     % len(challenged))
    if walled:
        notes.append(
            "Page-level checks were suppressed: most pages returned an anti-bot "
            "challenge, so any measurement of headings, structured data or text "
            "would describe the challenge page rather than the site. Re-run the "
            "audit once retrieval agents are allowed through.")
    if not dead and not walled and clean:
        check_meta_robots(index, graph, clean, findings)
        check_render_gap(index, graph, clean, findings, args)
        structured = check_structured_data(index, graph, clean, findings)
        check_readability(index, graph, clean, findings)
        check_canonicalisation(index, graph, clean, findings)
        check_agent_surfaces(index, graph, clean, findings, proactive)
    elif dead:
        notes.append("No page-level checks ran: the site returned nothing crawlable.")

    out = {
        "skill": SKILL,
        "version": VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "site": index["base_url"],
        "pages_analysed": len(clean),
        "pages_excluded_as_challenge": len(challenged),
        "findings": findings,
        "agent_review": build_agent_tasks(index, graph, clean, structured),
        "proactive": proactive,
        "metrics": structured,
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
