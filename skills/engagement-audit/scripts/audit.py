#!/usr/bin/env python3
"""
engagement-audit / audit.py

ON-SITE ENGAGEMENT checks: the visitor who does arrive - from an assistant's
citation, a search result or a link - can they tell where they are, find what
they came for, and take a next step? (The second half of the Round-2 problem.)

This skill reads the link graph and the PageRank distribution that
site-graph-pagerank produced and treats them as an orientation model: the shape
of a site's internal links is the shape of the path a visitor has to walk. It
makes no network calls of its own.

Usage:
    python3 audit.py --workdir ./_audit --out ./_audit/findings/engagement.json
"""
import argparse
import json
import os
import re
import sys
import time

SKILL = "engagement-audit"
VERSION = "1.0.0"

CTA_RE = re.compile(
    r"\b(get started|start free|book (a|an)? ?\w*|contact (us|sales|the)|buy now|"
    r"add to (cart|bag)|sign up|subscribe|request (a |an )?(quote|demo|call|sample)|"
    r"talk to|try (it )?free|learn more|see (plans|prices|pricing)|view pricing|"
    r"apply now|download|get in touch|enquire|enquiry|email (us|the)|call us|"
    r"order (now|online)|start a project|work with us|schedule a)\b", re.I)
BREADCRUMB_RE = re.compile(r"breadcrumb", re.I)
UTILITY_URL = re.compile(
    r"/(privacy|terms|legal|cookie|imprint|disclaimer|accessibility|sitemap|"
    r"thank-?you|404|login|signin|register|cart|checkout)(/|$)", re.I)


CHALLENGE_RE = re.compile(
    r"(just a moment|checking your browser|client challenge|verify (that )?you are "
    r"(a )?human|are you a robot|enable javascript and cookies|attention required|"
    r"access denied|ddos protection|browser verification|captcha|unusual traffic|"
    r"request blocked|security check)", re.I)


def challenge_urls(pages):
    """Anti-bot challenge pages have no navigation, no headings and no next step by
    construction. Measuring engagement on them would manufacture findings, so they
    are identified and excluded before anything is measured."""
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


def percentile(values, pct):
    if not values:
        return 0
    vals = sorted(values)
    k = int(round((len(vals) - 1) * pct))
    return vals[k]


# ---------------------------------------------------------------- graph-shape
def check_graph_shape(index, graph, pages, findings, challenged=frozenset()):
    m = graph["metrics"]
    n = m["nodes"]
    home = graph.get("home_url")

    def usable(urls):
        return [u for u in urls if not UTILITY_URL.search(u) and u not in challenged]

    orphans = usable(graph.get("orphan_urls", []))
    unreachable = usable(graph.get("unreachable_from_home_urls", []))
    if unreachable:
        findings.append(finding(
            "unreachable-by-clicking",
            "Pages cannot be reached by following links from the homepage",
            "high" if pr_mass(unreachable, graph) > 0.05 else "medium",
            "engagement", "A",
            "%d crawled page(s) are not reachable from the homepage by any chain of "
            "internal links (they were found only via the sitemap or an external "
            "reference): %s. A visitor who lands on the homepage can never arrive "
            "there, and a crawler that follows links will not find them either."
            % (len(unreachable), ", ".join(unreachable[:4])),
            "Link these pages from the navigation, a hub/section page, or from the "
            "related content that should lead to them. Being in the sitemap is not a "
            "substitute for being reachable.",
            urls=unreachable, graph=graph,
            details="Discoverability and engagement fail together here: the same "
                    "missing link hides the page from the crawler and from the reader.",
            verification="Click from the homepage to the page without using search or "
                         "the URL bar. If you cannot, the link is still missing."))
    elif orphans:
        findings.append(finding(
            "orphan-pages",
            "Pages that nothing links to",
            "medium", "engagement", "A",
            "%d crawled page(s) have zero inbound internal links: %s"
            % (len(orphans), ", ".join(orphans[:4])),
            "Link each orphan from the relevant section or hub page, or remove it if "
            "it is genuinely obsolete.",
            urls=orphans, graph=graph))

    buried = usable(graph.get("boilerplate_only_urls", []))
    if buried:
        findings.append(finding(
            "pages-linked-only-from-boilerplate",
            "Pages that appear only in the footer or global nav",
            "medium", "engagement", "A",
            "%d page(s) receive inbound links exclusively from site-wide boilerplate "
            "(header/footer/nav) and never from the body of any page: %s. Nothing in "
            "the site's actual content ever leads a reader to them, and repeated "
            "boilerplate links carry little weight."
            % (len(buried), ", ".join(buried[:4])),
            "Link these pages from the body copy of the pages whose readers need "
            "them - a product page should link its own pricing, a service page its "
            "own case studies.",
            urls=buried, graph=graph, confidence="medium",
            gate={"escalate_if_page_type_in": ["pricing", "product", "service",
                                               "contact", "signup", "about"],
                  "escalate_to": "high",
                  "note": "A commercially important page reachable only from the "
                          "footer is a real defect; a legal or utility page there is "
                          "normal."}))

    deep = usable(graph.get("deep_urls", []))
    if deep:
        findings.append(finding(
            "content-buried-deep",
            "Content sits four or more clicks from the homepage",
            "medium", "engagement", "A",
            "%d page(s) are %s+ hops from the homepage over internal links: %s"
            % (len(deep),
               min(graph["nodes"][u]["hops_from_home"] or 4 for u in deep),
               ", ".join(deep[:4])),
            "Flatten the path to this content with hub pages, related-content links "
            "or navigation entries so anything that matters is within about three "
            "clicks.",
            urls=deep, graph=graph))

    dead_ends = usable(graph.get("dangling_urls", []))
    if dead_ends:
        mass = pr_mass(dead_ends, graph)
        findings.append(finding(
            "dead-end-pages",
            "Pages offer the reader nowhere to go next",
            "high" if mass > 0.15 else "medium", "engagement", "E",
            "%d page(s) contain no internal links at all, and they hold %.1f%% of the "
            "site's internal PageRank: %s. A visitor arriving from an assistant's "
            "citation lands, reads, and has no offered next step."
            % (len(dead_ends), mass * 100, ", ".join(dead_ends[:4])),
            "Give every content page at least one deliberate next step: a related "
            "page, the relevant product or pricing page, and a way to get in touch.",
            urls=dead_ends, graph=graph))

    gini = m["pagerank_gini"]
    if n >= 8 and gini is not None:
        if gini < 0.12 and m["boilerplate_only_ratio"] > 0.4:
            findings.append(finding(
                "no-navigational-hierarchy",
                "Every page looks equally important - there is no hierarchy",
                "medium", "engagement", "E",
                "PageRank is almost perfectly flat across %d pages (Gini %.3f, "
                "normalised entropy %.3f) and %.0f%% of pages receive inbound links "
                "only from boilerplate. The link structure is a repeated menu rather "
                "than a considered path: nothing signals what matters most, to a "
                "reader or to a crawler."
                % (n, gini, m["pagerank_entropy_normalised"],
                   m["boilerplate_only_ratio"] * 100),
                "Introduce a real hierarchy: hub pages per theme, body-copy links "
                "from general pages down to specific ones, and fewer, more purposeful "
                "global nav entries.",
                urls=[home] if home else [], graph=graph,
                data={"pagerank_gini": gini,
                      "entropy": m["pagerank_entropy_normalised"]}))
        elif gini > 0.62 and m["avg_out_degree"] < 6:
            findings.append(finding(
                "hub-and-spoke-structure",
                "Almost all internal weight sits on a couple of pages",
                "medium", "engagement", "E",
                "The top 3 pages hold %.0f%% of internal PageRank (Gini %.3f) and the "
                "average page links to only %.1f others. Content pages barely link to "
                "each other, so a reader who lands deep in the site has to return to "
                "the homepage to get anywhere."
                % (m["pagerank_mass_top3"] * 100, gini, m["avg_out_degree"]),
                "Cross-link related content directly, and give each section a hub "
                "page that links across rather than only up.",
                urls=[home] if home else [], graph=graph))

    with_nav = sum(1 for p in pages.values() if p.get("boilerplate_link_count", 0) > 0)
    nav_share = with_nav / max(1, len(pages))
    if m["nav_core_size"] == 0 and n >= 6 and nav_share < 0.3:
        findings.append(finding(
            "no-consistent-global-navigation",
            "There is no navigation shared across pages",
            "high", "engagement", "E",
            "No internal link is shared by the header/footer/nav of the crawled "
            "pages, and only %.0f%% of the %d pages carry any navigation markup at "
            "all. A visitor's sense of where they are and what else exists resets on "
            "every page." % (nav_share * 100, n),
            "Ship one consistent global navigation (and footer) on every template, "
            "with the same primary destinations in the same order.",
            urls=[home] if home else [], graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm the pages genuinely lack a "
                  "shared nav rather than rendering it with JavaScript."}))


# ---------------------------------------------------------------- page-level
def check_pages(index, graph, pages, findings):
    top = set(graph["budget"]["deep_check_urls"])
    no_viewport, multi_h1, no_cta, alt_gaps, heavy = [], [], [], [], []
    for url, p in pages.items():
        meta = p.get("meta") or {}
        if not meta.get("viewport"):
            no_viewport.append(url)
        if p.get("h1_count", 0) > 1:
            multi_h1.append(url)
        text = (p.get("text") or "") + " " + " ".join(
            l.get("anchor", "") for l in (p.get("links") or []))
        # Deliberately narrow: fire only when the page offers NO onward step of any
        # kind - no call to action, no contact link, no form, and no link out of the
        # body content. Whether an existing next step is a GOOD one is a judgement
        # call, and it belongs to the agent's orientation review, not to a regex.
        has_contact_link = any(
            (l.get("target") or "").startswith(("mailto:", "tel:"))
            or (l.get("href") or "").startswith(("mailto:", "tel:"))
            for l in (p.get("links") or []))
        body_links = max(0, p.get("internal_link_count", 0)
                         - p.get("boilerplate_link_count", 0))
        if url in top and not UTILITY_URL.search(url) and not CTA_RE.search(text) \
                and not has_contact_link and not p.get("forms") and body_links == 0:
            no_cta.append(url)
        imgs = p.get("images") or {}
        if imgs.get("count", 0) >= 8 and \
                imgs.get("missing_alt", 0) / max(1, imgs["count"]) > 0.5:
            alt_gaps.append(url)
        if p.get("html_bytes", 0) > 1_200_000 or (p.get("scripts") or {}).get("external", 0) > 35:
            heavy.append(url)

    if no_viewport:
        findings.append(finding(
            "missing-mobile-viewport",
            "Pages are not set up for mobile screens",
            "high" if len(no_viewport) > len(pages) * 0.5 else "medium",
            "engagement", "E",
            "%d of %d pages have no viewport meta tag: %s. On a phone these render at "
            "desktop width and are zoomed out, which is the fastest way to lose a "
            "visitor who arrived from a chat answer on their phone."
            % (len(no_viewport), len(pages), ", ".join(no_viewport[:4])),
            "Add <meta name=\"viewport\" content=\"width=device-width, "
            "initial-scale=1\"> to every template and check the layout at 375px wide.",
            urls=no_viewport, graph=graph))

    if multi_h1:
        findings.append(finding(
            "ambiguous-page-headline",
            "Pages carry more than one top-level headline",
            "low", "engagement", "C",
            "%d page(s) contain multiple <h1> elements: %s. Both a reader skimming "
            "and a machine summarising have to guess which one is the page's subject."
            % (len(multi_h1), ", ".join(multi_h1[:4])),
            "Use exactly one H1 per page - the page's subject - and demote the rest "
            "to H2.",
            urls=multi_h1, graph=graph))

    if no_cta:
        findings.append(finding(
            "no-next-step-offered",
            "Important pages offer no obvious next action",
            "medium", "engagement", "E",
            "%d of the highest-PageRank pages contain no recognisable call to action "
            "in their text or link anchors: %s"
            % (len(no_cta), ", ".join(no_cta[:4])),
            "Add one clear, specific next step per page, worded as the action the "
            "reader wants (\"See pricing\", \"Book a 20-minute call\") rather than a "
            "generic \"Learn more\".",
            urls=no_cta, graph=graph, confidence="medium",
            gate={"requires_agent_confirmation": "Confirm from the page text that no "
                  "next step is offered; some pages legitimately have none (legal, "
                  "archive, confirmation pages)."}))

    if alt_gaps:
        findings.append(finding(
            "images-without-alt-text",
            "Image-heavy pages have little alt text",
            "low", "engagement", "C",
            "%d page(s) carry 8+ images with more than half missing alt text: %s"
            % (len(alt_gaps), ", ".join(alt_gaps[:4])),
            "Write alt text that states what the image shows. It serves screen "
            "readers first, and it is the only way the content of an image reaches a "
            "text-based reader at all.",
            urls=alt_gaps, graph=graph))

    if heavy:
        findings.append(finding(
            "heavy-pages",
            "Pages ship far more code than content",
            "medium", "engagement", "E",
            "%d page(s) exceed 1.2 MB of HTML or load 35+ external scripts: %s"
            % (len(heavy), ", ".join(heavy[:4])),
            "Cut the script payload on these templates - defer what is not needed for "
            "first paint and remove tags nobody reads the data from.",
            urls=heavy, graph=graph))

    latencies = [n["elapsed_ms"] for n in graph["nodes"].values() if n["elapsed_ms"]]
    p90 = percentile(latencies, 0.9)
    med = percentile(latencies, 0.5)
    if p90 > 2500:
        slow = sorted([u for u, n in graph["nodes"].items() if n["elapsed_ms"] >= p90],
                      key=lambda u: -graph["nodes"][u]["elapsed_ms"])
        findings.append(finding(
            "slow-server-responses",
            "The server is slow to answer",
            "high" if p90 > 5000 else "medium", "engagement", "E",
            "Median server response was %d ms and the 90th percentile %d ms across %d "
            "pages (measured as time-to-full-response for the HTML document alone, "
            "before any assets). Slowest: %s"
            % (med, p90, len(latencies), ", ".join(slow[:3])),
            "Investigate server response time on the slowest templates - caching, "
            "database queries, or origin location. This measurement excludes images "
            "and scripts, so the experienced page load is slower still.",
            urls=slow[:10], graph=graph,
            data={"median_ms": med, "p90_ms": p90}))


def check_broken_links(index, graph, pages, findings):
    # 403/429/503 mean "refused this client", not "this page does not exist" -
    # counting them as broken links would blame the site for blocking the auditor.
    # crawl-render-audit reports those separately as a bot wall.
    BROKEN = {404, 410, 400, 500, 502, 504}
    bad_status = {u: rec.get("status") for u, rec in index["pages"].items()
                  if rec.get("status") in BROKEN}
    if not bad_status:
        return
    sources = {}
    for url, p in pages.items():
        for l in p.get("links") or []:
            t = l.get("target")
            if t in bad_status:
                sources.setdefault(t, set()).add(url)
    if not sources:
        return
    total_links = sum(len(v) for v in sources.values())
    worst = sorted(sources.items(), key=lambda kv: -len(kv[1]))
    findings.append(finding(
        "broken-internal-links",
        "Internal links point at pages that do not exist",
        "high" if pr_mass([u for v in sources.values() for u in v], graph) > 0.15
        else "medium",
        "engagement", "A",
        "%d internal link(s) across the crawled pages resolve to error responses. "
        "Examples: %s" % (total_links,
                          "; ".join("%s (HTTP %s, linked from %d page(s))"
                                    % (t, bad_status[t], len(s)) for t, s in worst[:3])),
        "Fix or remove these links. Broken links waste crawl budget, and a visitor "
        "who hits one from a cited page usually leaves.",
        urls=sorted({u for v in sources.values() for u in v}), graph=graph,
        data={"broken_targets": {t: {"status": bad_status[t],
                                     "linked_from": sorted(s)[:5]}
                                 for t, s in worst[:15]}},
        verification="Request each target URL and confirm it returns 200, or that no "
                     "page still links to it."))


def check_orientation(index, graph, pages, findings):
    n = len(pages)
    has_search = any((p.get("search_inputs") or 0) > 0 for p in pages.values())
    breadcrumbed = sum(1 for p in pages.values()
                       if BREADCRUMB_RE.search(json.dumps(p.get("meta") or {}))
                       or any("breadcrumb" in (r or "").lower()
                              for r in [json.dumps(p.get("jsonld_raw") or [])]))
    deep_pages = [u for u, node in graph["nodes"].items()
                  if (node.get("hops_from_home") or 0) >= 2]
    if n >= 25 and not has_search:
        findings.append(finding(
            "no-site-search",
            "A large site offers no search",
            "low", "engagement", "E",
            "%d pages crawled and no search input was found on any of them." % n,
            "Add site search. On a site of this size it is often the fastest path "
            "from 'I arrived from a chat answer' to 'I found the specific thing'.",
            urls=[graph.get("home_url")], graph=graph))
    if deep_pages and breadcrumbed == 0 and n >= 12:
        findings.append(finding(
            "no-breadcrumbs-on-deep-pages",
            "Deep pages do not say where they sit in the site",
            "low", "engagement", "E",
            "%d page(s) are two or more hops from the homepage and no BreadcrumbList "
            "markup or breadcrumb navigation was detected anywhere."
            % len(deep_pages),
            "Add breadcrumbs (with BreadcrumbList JSON-LD) to section and detail "
            "templates so a visitor arriving directly on a deep page can see the "
            "context and move up.",
            urls=deep_pages[:20], graph=graph))

    boiler = sum(p.get("boilerplate_link_count", 0) for p in pages.values())
    content_links = sum(max(0, p.get("internal_link_count", 0)
                            - p.get("boilerplate_link_count", 0))
                        for p in pages.values())
    if content_links and boiler / max(1, content_links) > 4 and n >= 8:
        findings.append(finding(
            "navigation-drowns-the-content",
            "Menu links vastly outnumber links inside the content",
            "medium", "engagement", "E",
            "Across the crawled pages there are %d boilerplate (nav/header/footer) "
            "internal links against %d links inside body content - a ratio of %.1f:1. "
            "The reader is given a menu instead of a path."
            % (boiler, content_links, boiler / max(1, content_links)),
            "Reduce the global menu to the destinations that matter and add "
            "contextual links inside the content, where a reader is actually deciding "
            "what to do next.",
            urls=[graph.get("home_url")], graph=graph,
            data={"boilerplate_links": boiler, "content_links": content_links}))


# ---------------------------------------------------------------- agent tasks
def build_agent_tasks(index, graph, pages):
    tasks = []
    for i, url in enumerate(graph["budget"]["deep_check_urls"][:10], start=1):
        p = pages.get(url) or {}
        node = graph["nodes"].get(url, {})
        tasks.append({
            "task_id": "%s:orientation:%02d" % (SKILL, i),
            "type": "orientation_review",
            "url": url,
            "instruction": (
                "Imagine a visitor who has just been sent here by an AI assistant's "
                "answer and has no other context. From the text below alone, decide: "
                "(1) within the first screen of content, is it clear what this page "
                "is and who it is for - quote the sentence that does it, or say none "
                "does; (2) is there a specific, obvious next action; (3) does the "
                "page answer the question that would have caused an assistant to cite "
                "it, or does it only market. Judge only from the text supplied."
            ),
            "payload": {
                "title": p.get("title"),
                "headings": [h["text"] for h in (p.get("headings") or [])][:8],
                "above_fold_text": p.get("above_fold_text", "")[:1200],
                "link_anchors_sample": [l.get("anchor") for l in (p.get("links") or [])
                                        if l.get("anchor")][:25],
                "pagerank_rank": node.get("pagerank_rank"),
                "hops_from_home": node.get("hops_from_home"),
            },
            "emit": {
                "finding_key": "weak-above-fold-orientation | no-next-step-offered | "
                               "marketing-without-substance",
                "severity_base": "medium",
                "category": "engagement",
                "mechanism": "E",
                "evidence_requirement": "quote the page text you judged, or state "
                                        "explicitly that the relevant text is absent",
            },
        })
    tasks.append({
        "task_id": "%s:journey:01" % SKILL,
        "type": "journey_review",
        "instruction": (
            "Using the link-graph summary below, judge whether a visitor who lands on "
            "a high-PageRank page can plausibly reach the page that would answer a "
            "buying question (pricing, contact, product detail) without returning to "
            "the homepage. Name the specific missing link if not. Base this only on "
            "the links listed."
        ),
        "payload": {
            "metrics": graph["metrics"],
            "top_pages": [
                {"url": u,
                 "title": (pages.get(u) or {}).get("title"),
                 "hops_from_home": graph["nodes"][u].get("hops_from_home"),
                 "out_links_sample": graph["edges_out"].get(u, [])[:12]}
                for u in graph["budget"]["deep_check_urls"][:8]
            ],
        },
        "emit": {
            "finding_key": "broken-visitor-journey",
            "severity_base": "medium", "category": "engagement", "mechanism": "E",
        },
    })
    return tasks


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--out", default=None)
    args = ap.parse_args(argv)

    index, graph, pages = load_workdir(args.workdir)
    findings, notes = [], []
    challenged = challenge_urls(pages)
    share = len(challenged) / max(1, len(pages))
    clean = {u: p for u, p in pages.items()
             if u not in challenged and (p.get("status") or 200) < 400}
    if challenged and share < 0.4:
        notes.append("%d anti-bot challenge page(s) were excluded from the "
                     "measurements below." % len(challenged))
    if clean and share < 0.4:
        check_graph_shape(index, graph, clean, findings, challenged)
        check_pages(index, graph, clean, findings)
        check_broken_links(index, graph, clean, findings)
        check_orientation(index, graph, clean, findings)
    elif share >= 0.4:
        notes.append("No engagement checks ran: %.0f%% of fetched pages are anti-bot "
                     "challenge pages, so the crawled structure is not this site's "
                     "structure." % (share * 100))
    else:
        notes.append("No engagement checks ran: the crawl returned no readable page.")
    if index.get("crawl_truncated"):
        notes.append("The crawl hit its page cap, so orphan and unreachable-page "
                     "checks were withheld: at this sample size their absence of "
                     "inbound links cannot be distinguished from the cap.")

    proactive = [{
        "key": "answer-the-question-that-cited-you",
        "skill": SKILL,
        "title": "Give the top-PageRank pages a direct answer section",
        "rationale": "Visitors arriving from an assistant already have a question in "
                     "mind. A short, plainly-worded answer block near the top of the "
                     "highest-PageRank pages (%s) serves that visitor and is also the "
                     "text most likely to be quoted next time."
                     % ", ".join(graph["budget"]["deep_check_urls"][:3]),
        "priority": "medium", "effort": "low",
    }, {
        "key": "cross-link-by-intent",
        "skill": SKILL,
        "title": "Cross-link content pages by reader intent, not only by menu",
        "rationale": "Contextual links inside body copy are what turn a single cited "
                     "page into a visit. They also redistribute PageRank towards the "
                     "pages that convert, instead of concentrating it on the homepage.",
        "priority": "low", "effort": "low",
    }]

    out = {
        "skill": SKILL, "version": VERSION,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "site": index["base_url"], "pages_analysed": len(pages),
        "findings": findings,
        "agent_review": build_agent_tasks(index, graph, pages),
        "proactive": proactive,
        "metrics": {
            "pagerank_gini": graph["metrics"]["pagerank_gini"],
            "avg_out_degree": graph["metrics"]["avg_out_degree"],
            "dead_ends": graph["metrics"]["dangling_pages"],
            "unreachable_from_home": graph["metrics"]["unreachable_from_home"],
            "median_response_ms": graph["metrics"]["median_response_ms"],
            "bot_wall_share": round(share, 3),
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
