#!/usr/bin/env python3
"""
audit-orchestrator / run_audit.py   (marketplace ENTRYPOINT)

Composes the marketplace into one audit report.

    phase 1  collect   site-graph-pagerank  -> crawl + link graph + PageRank
                       crawl-render-audit   -> discoverability evidence
                       freshness-corroboration -> trust evidence
                       engagement-audit     -> engagement evidence
                       => deterministic findings + a list of review tasks

    phase 2  (the agent) reads collect/agent_tasks.json, answers the judgement
             calls under the rules in the SKILL.md, writes agent_output.json

    phase 3  finalize  resolves gates with the agent's answers, cross-checks
                       page importance against PageRank position, escalates
                       severity by affected PageRank mass, merges, de-duplicates,
                       prioritises, validates and emits the report

Usage:
    python3 run_audit.py --url example.com --workdir ./_audit --phase collect
    python3 run_audit.py --workdir ./_audit --phase finalize \
        --agent-output ./_audit/agent_output.json --out ./_audit/report.json

    # no agent available (deterministic-only run, documented as such):
    python3 run_audit.py --url example.com --workdir ./_audit --phase all \
        --out report.json
"""
import argparse
import json
import os
import subprocess
import sys
import time

VERSION = "1.0.0"
SKILL = "audit-orchestrator"

HERE = os.path.dirname(os.path.abspath(__file__))
SKILLS_DIR = os.path.abspath(os.path.join(HERE, "..", ".."))

SEV_ORDER = ["low", "medium", "high", "critical"]
SEV_WEIGHT = {"critical": 25, "high": 12, "medium": 5, "low": 2}
HIGH_VALUE_TYPES = {"pricing", "product", "service", "contact", "signup",
                    "about", "booking", "location", "case-study"}

# Prevalence changes the meaning of some defects and not others. A render gap on
# pages holding a third of the site's PageRank is a materially bigger problem than
# the same gap on one page; "no structured data anywhere" is exactly as serious
# whether the site has 9 pages or 900. Only the checks listed here are re-weighted
# by affected PageRank mass, so severity never inflates just because a site is
# small or a check happens to be site-wide by construction.
PREVALENCE_SENSITIVE = {
    "js-render-gap", "thin-served-text", "pages-marked-noindex",
    "pages-block-snippets", "structured-data-partial", "facts-locked-in-images",
    "duplicate-page-titles", "missing-h1-on-key-pages",
    "dead-end-pages", "broken-internal-links", "unreachable-by-clicking",
    "pages-linked-only-from-boilerplate", "content-buried-deep",
    "missing-mobile-viewport", "slow-server-responses", "heavy-pages",
    "no-next-step-offered", "undated-content", "orphan-pages",
    "buried-high-value-pages", "content-appears-abandoned",
}

CONSUMERS = [
    ("crawl-render-audit", "crawl-render.json"),
    ("freshness-corroboration", "freshness.json"),
    ("engagement-audit", "engagement.json"),
]


def run(cmd, timeout):
    started = time.time()
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    return {
        "cmd": " ".join(os.path.basename(c) if i == 1 else c
                        for i, c in enumerate(cmd)),
        "returncode": proc.returncode,
        "seconds": round(time.time() - started, 2),
        "stdout": proc.stdout[-4000:],
        "stderr": proc.stderr[-4000:],
    }


def bump(sev, steps=1):
    i = min(len(SEV_ORDER) - 1, SEV_ORDER.index(sev) + steps)
    return SEV_ORDER[i]


# ------------------------------------------------------------------ collect
def phase_collect(args):
    t0 = time.time()
    os.makedirs(args.workdir, exist_ok=True)
    steps = []

    graph_path = os.path.join(args.workdir, "graph", "graph.json")
    if args.skip_crawl and os.path.exists(graph_path):
        steps.append({"cmd": "site-graph-pagerank (reused existing workdir)",
                      "returncode": 0, "seconds": 0.0, "stdout": "", "stderr": ""})
    else:
        if not args.url:
            raise SystemExit("--url is required unless --skip-crawl and a graph "
                             "already exists in --workdir")
        steps.append(run([
            sys.executable,
            os.path.join(SKILLS_DIR, "site-graph-pagerank", "scripts", "build_graph.py"),
            "--url", args.url, "--workdir", args.workdir,
            "--max-pages", str(args.max_pages),
            "--max-depth", str(args.max_depth),
            "--budget-seconds", str(args.crawl_budget_seconds),
            "--concurrency", str(args.concurrency),
            "--timeout", str(args.timeout),
        ] + (["--ignore-robots"] if args.ignore_robots else []),
            timeout=args.crawl_budget_seconds + 60))
        if steps[-1]["returncode"] != 0:
            print(steps[-1]["stderr"], file=sys.stderr)
            raise SystemExit("site-graph-pagerank failed; cannot continue.")

    findings_dir = os.path.join(args.workdir, "findings")
    os.makedirs(findings_dir, exist_ok=True)
    for skill, out_name in CONSUMERS:
        steps.append(run([
            sys.executable,
            os.path.join(SKILLS_DIR, skill, "scripts", "audit.py"),
            "--workdir", args.workdir,
            "--out", os.path.join(findings_dir, out_name),
        ], timeout=180))

    with open(graph_path, encoding="utf-8") as fh:
        graph = json.load(fh)
    with open(os.path.join(args.workdir, "crawl", "index.json"), encoding="utf-8") as fh:
        index = json.load(fh)

    findings, proactive, tasks, metrics, notes = [], [], [], {}, []
    for skill, out_name in CONSUMERS:
        path = os.path.join(findings_dir, out_name)
        if not os.path.exists(path):
            notes.append("%s produced no output; its checks are missing from this "
                         "report." % skill)
            continue
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        findings.extend(data.get("findings", []))
        proactive.extend(data.get("proactive", []))
        tasks.extend(data.get("agent_review", []))
        metrics[skill] = data.get("metrics", {})
        notes.extend(data.get("notes", []))

    # The one judgement the orchestrator owns itself, because more than one skill
    # depends on it: what KIND of page is each high-PageRank page. It resolves the
    # gates the consumer skills declared, and it is the semantic half of the
    # importance-vs-authority cross-check performed in finalize.
    pages_dir = os.path.join(args.workdir, "crawl", "pages")
    parsed = {}
    for name in sorted(os.listdir(pages_dir)):
        if name.endswith(".json"):
            with open(os.path.join(pages_dir, name), encoding="utf-8") as fh:
                rec = json.load(fh)
                parsed[rec["url"]] = rec

    classify_urls = list(dict.fromkeys(
        graph["budget"]["deep_check_urls"]
        + graph.get("boilerplate_only_urls", [])[:10]
        + graph.get("orphan_urls", [])[:10]
        + graph.get("unreachable_from_home_urls", [])[:10]
        + graph.get("dangling_urls", [])[:10]
    ))[:30]
    tasks.insert(0, {
        "task_id": "%s:page-type:01" % SKILL,
        "type": "page_type_classification",
        "instruction": (
            "Classify each page below into exactly one of: homepage, product, "
            "pricing, service, about, contact, signup, booking, location, "
            "case-study, article, listing, docs, legal, utility, other. Judge from "
            "the title, headings and text excerpt only - never from the URL pattern "
            "alone, which differs from site to site. Also mark commercial_importance "
            "as high / medium / low: high means a page a prospective customer needs "
            "in order to buy, book, or make contact. Return "
            "{\"page_types\": {\"<url>\": {\"type\": ..., \"commercial_importance\": "
            "...}}}."
        ),
        "payload": {
            "pages": [
                {
                    "url": u,
                    "title": (parsed.get(u) or {}).get("title"),
                    "headings": [h["text"] for h in
                                 ((parsed.get(u) or {}).get("headings") or [])][:6],
                    "excerpt": ((parsed.get(u) or {}).get("text") or "")[:700],
                    "pagerank_rank": graph["nodes"].get(u, {}).get("pagerank_rank"),
                    "pagerank_percentile": graph["nodes"].get(u, {}).get("pagerank_percentile"),
                    "hops_from_home": graph["nodes"].get(u, {}).get("hops_from_home"),
                    "inbound_links": graph["nodes"].get(u, {}).get("in_degree"),
                    "inbound_content_links": graph["nodes"].get(u, {}).get("in_degree_content"),
                }
                for u in classify_urls
            ]
        },
        "emit": {"produces": "page_types, consumed by gate resolution and by the "
                             "importance-vs-authority cross-check"},
    })

    gates = [
        {
            "finding_key": f["key"],
            "skill": f["skill"],
            "gate": f["gate"],
            "title": f["title"],
            "evidence": f["evidence"],
            "affected_urls": f["affected_urls"][:10],
        }
        for f in findings if f.get("gate")
    ]

    collect_dir = os.path.join(args.workdir, "collect")
    os.makedirs(collect_dir, exist_ok=True)
    deterministic = {
        "site": index["base_url"],
        "collected_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "collect_seconds": round(time.time() - t0, 2),
        "findings": findings,
        "proactive": proactive,
        "metrics": metrics,
        "notes": notes,
        "steps": steps,
    }
    with open(os.path.join(collect_dir, "deterministic.json"), "w", encoding="utf-8") as fh:
        json.dump(deterministic, fh, indent=2, ensure_ascii=False)

    agent_tasks = {
        "site": index["base_url"],
        "protocol": "See references/agent-adjudication-protocol.md. Answer only from "
                    "the payload supplied with each task; never assert a fact about "
                    "the site that is not in the evidence. Write the result to "
                    "agent_output.json.",
        "expected_output_shape": {
            "page_types": {"<url>": {"type": "...", "commercial_importance": "high|medium|low"}},
            "gate_decisions": {"<finding_key>": {"confirmed": True, "note": "why"}},
            "findings": [{
                "key": "kebab-case-key", "title": "...",
                "severity_base": "critical|high|medium|low",
                "category": "discoverability|trust|engagement",
                "mechanism": "A|B|C|D|E|F",
                "evidence": "must quote or cite the supplied evidence",
                "affected_urls": ["..."],
                "confidence": "high|medium|low",
                "suggested_action": {"summary": "...", "priority": "...",
                                     "details": "...", "verification": "..."},
            }],
            "proactive": [{"key": "...", "title": "...", "rationale": "...",
                           "priority": "...", "effort": "..."}],
            "tool_availability": {"web_search": False, "fetch": False},
        },
        "gates_to_resolve": gates,
        "tasks": tasks,
    }
    with open(os.path.join(collect_dir, "agent_tasks.json"), "w", encoding="utf-8") as fh:
        json.dump(agent_tasks, fh, indent=2, ensure_ascii=False)

    print("collect complete in %.1fs: %d deterministic findings, %d review tasks, "
          "%d gates awaiting adjudication"
          % (time.time() - t0, len(findings), len(tasks), len(gates)))
    print("  tasks:  %s" % os.path.join(collect_dir, "agent_tasks.json"))
    print("  next:   answer them per the SKILL.md, write agent_output.json, then run "
          "--phase finalize")
    return deterministic


# ------------------------------------------------------------------ finalize
def load_agent_output(path):
    if not path:
        return {}, ["No agent adjudication was supplied: this run reports the "
                    "deterministic checks only. Findings that depend on judgement "
                    "(page-type gates, corroboration, orientation quality) are either "
                    "reported at reduced confidence or omitted, and are listed under "
                    "limitations."]
    if not os.path.exists(path):
        raise SystemExit("--agent-output %s not found" % path)
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    return data, []


def resolve_gates(findings, agent, graph, page_types, suppressed):
    kept = []
    decisions = agent.get("gate_decisions") or {}
    for f in findings:
        gate = f.get("gate")
        if not gate:
            kept.append(f)
            continue
        if "requires_agent_confirmation" in gate:
            d = decisions.get(f["key"])
            if d is None:
                f["confidence"] = "medium" if f.get("confidence") == "high" else f.get("confidence", "medium")
                f["evidence"] += (" [Not adjudicated in this run: the check that would "
                                  "rule out a false positive here (%s) was not "
                                  "performed, so treat this finding as provisional.]"
                                  % gate["requires_agent_confirmation"])
            elif not d.get("confirmed", False):
                suppressed.append({"key": f["key"], "skill": f["skill"],
                                   "reason": "agent rejected gate: %s"
                                             % (d.get("note") or "no note")})
                continue
            else:
                f["evidence"] += " [Confirmed by review: %s]" % (d.get("note") or "confirmed")
                f["detection"] = "hybrid"
        if "escalate_if_page_type_in" in gate:
            hits = [u for u in f.get("affected_urls", [])
                    if (page_types.get(u, {}).get("type") in gate["escalate_if_page_type_in"]
                        or page_types.get(u, {}).get("commercial_importance") == "high")]
            if hits:
                f["severity_base"] = gate.get("escalate_to", bump(f["severity_base"]))
                f["detection"] = "hybrid"
                f["evidence"] += (" [Escalated: %d of the affected pages are "
                                  "commercially important (%s).]"
                                  % (len(hits), ", ".join(hits[:3])))
        f.pop("gate", None)
        kept.append(f)
    return kept


def importance_vs_authority(graph, page_types, pages_meta):
    """
    The cross-check that needs BOTH halves of this design: semantic importance
    (what the page is for - only a language model can tell) against structural
    authority (where the link graph actually puts it - only a computation can tell).
    A page that matters commercially but sits at the bottom of the PageRank
    distribution is buried, and neither signal alone can say so.
    """
    out = []
    nodes = graph["nodes"]
    buried = []
    for url, cls in (page_types or {}).items():
        node = nodes.get(url)
        if not node:
            continue
        important = (cls.get("type") in HIGH_VALUE_TYPES
                     or cls.get("commercial_importance") == "high")
        if not important:
            continue
        pct = node.get("pagerank_percentile", 1.0)
        hops = node.get("hops_from_home")
        content_in = node.get("in_degree_content", 0)
        reasons = []
        if pct is not None and pct < 0.4:
            reasons.append("PageRank percentile %.2f (rank %s of %d)"
                           % (pct, node.get("pagerank_rank"), len(nodes)))
        if content_in == 0:
            reasons.append("no links from any page's body content")
        if hops is None:
            reasons.append("not reachable from the homepage by links")
        elif hops >= 3:
            reasons.append("%d clicks from the homepage" % hops)
        if reasons:
            buried.append((url, cls.get("type"), reasons))
    if buried:
        urls = [u for u, _, _ in buried]
        mass = round(sum(nodes[u]["pagerank"] for u in urls), 4)
        detail = "; ".join("%s (%s): %s" % (u, t, ", ".join(r)) for u, t, r in buried[:5])
        out.append({
            "key": "buried-high-value-pages",
            "skill": SKILL,
            "title": "Commercially important pages sit at the bottom of the site's "
                     "own link structure",
            "severity_base": "high" if len(buried) > 1 else "medium",
            "category": "engagement",
            "mechanism": "A",
            "evidence": "%d page(s) classified as commercially important hold weak "
                        "positions in the internal link graph, together carrying only "
                        "%.1f%% of internal PageRank: %s"
                        % (len(buried), mass * 100, detail),
            "detection": "hybrid",
            "confidence": "high",
            "affected_urls": urls[:25],
            "affected_count": len(urls),
            "pagerank_mass_affected": mass,
            "suggested_action": {
                "summary": "Link these pages from the body content of the pages that "
                           "already hold the site's link weight, and add them to the "
                           "primary navigation where they belong.",
                "priority": "high",
                "details": "Structural authority follows links. A pricing or contact "
                           "page that only the footer points at is hard for a visitor "
                           "to reach and carries little weight for a crawler deciding "
                           "what this site is mainly about.",
                "verification": "Re-run the audit and confirm the page's PageRank "
                                "percentile and inbound content-link count have risen.",
            },
            "data": {"buried": [{"url": u, "type": t, "reasons": r}
                                for u, t, r in buried[:20]]},
        })
    return out


def validate_agent_findings(agent, known_urls, rejected):
    ok = []
    for f in (agent.get("findings") or []):
        why = None
        if not isinstance(f, dict):
            why = "not an object"
        elif not f.get("title") or not f.get("evidence"):
            why = "missing title or evidence"
        elif f.get("severity_base") not in SEV_ORDER:
            why = "severity_base %r not one of %s" % (f.get("severity_base"), SEV_ORDER)
        elif not (f.get("suggested_action") or {}).get("summary"):
            why = "no suggested_action.summary"
        else:
            bad = [u for u in (f.get("affected_urls") or []) if u not in known_urls]
            if bad:
                why = "affected_urls not in the crawled set: %s" % ", ".join(bad[:3])
        if why:
            rejected.append({"title": (f or {}).get("title", "(untitled)"), "reason": why})
            continue
        f.setdefault("key", "agent-" + str(abs(hash(f["title"])) % 10 ** 8))
        f["skill"] = f.get("skill") or "agent-adjudication"
        f["detection"] = "agent"
        f.setdefault("confidence", "medium")
        f.setdefault("category", "discoverability")
        f.setdefault("mechanism", "B")
        f.setdefault("affected_urls", [])
        f["affected_count"] = len(f["affected_urls"])
        f.setdefault("pagerank_mass_affected", 0.0)
        ok.append(f)
    return ok


def apply_pagerank_severity(findings, site_scope_urls):
    """
    Severity is not just 'which check fired' - it is 'how much of the site this
    actually affects'. PageRank mass is the weighting: a render gap on pages
    holding a third of the site's internal weight is a different problem from the
    same gap on one forgotten page.

    Two guards keep this honest:
      * only checks in PREVALENCE_SENSITIVE are re-weighted at all;
      * findings whose scope is the whole site (robots.txt, canonical origin,
        entity identity) are left at their base severity, because 'affected
        PageRank mass' is not a meaningful quantity for them.
    """
    for f in findings:
        mass = f.get("pagerank_mass_affected") or 0.0
        base = f.get("severity_base", "medium")
        urls = set(f.get("affected_urls") or [])
        site_scoped = (not urls) or urls.issubset(site_scope_urls)
        f["scope"] = "site" if site_scoped else "pages"
        sev, reason = base, "base severity for this check"
        if not site_scoped and f.get("key") in PREVALENCE_SENSITIVE:
            if mass >= 0.35 and f.get("affected_count", 0) >= 3 and base != "critical":
                # Prevalence can raise a finding to 'high' but never to 'critical'.
                # Critical is reserved for defects that are fatal by their nature
                # (nothing can crawl the site, nothing renders), which the checks
                # themselves set as a base severity - it is not something breadth
                # alone should manufacture, and it stops severities compounding
                # when a gate has already escalated a finding.
                sev = "high" if bump(base) == "critical" else bump(base)
                if sev != base:
                    reason = ("escalated: affected pages carry %.0f%% of the site's "
                              "internal PageRank" % (mass * 100))
            elif mass <= 0.02 and f.get("affected_count", 0) <= 1 and base in ("high", "critical"):
                sev = SEV_ORDER[max(0, SEV_ORDER.index(base) - 1)]
                reason = ("de-escalated: affects a single page carrying under 2% of "
                          "internal PageRank")
        f["severity"] = sev
        f["severity_reason"] = reason
    return findings


def dedupe(findings):
    by_key = {}
    for f in findings:
        k = f.get("key")
        if k in by_key:
            prev = by_key[k]
            if SEV_ORDER.index(f["severity"]) > SEV_ORDER.index(prev["severity"]):
                by_key[k] = f
            else:
                prev["affected_urls"] = sorted(set(prev["affected_urls"])
                                               | set(f.get("affected_urls", [])))[:25]
        else:
            by_key[k] = f
    return list(by_key.values())


def score(findings, category):
    s = 100
    for f in findings:
        if f.get("category") == category:
            s -= SEV_WEIGHT.get(f["severity"], 0)
    return max(0, s)


def phase_finalize(args):
    with open(os.path.join(args.workdir, "collect", "deterministic.json"),
              encoding="utf-8") as fh:
        det = json.load(fh)
    with open(os.path.join(args.workdir, "graph", "graph.json"), encoding="utf-8") as fh:
        graph = json.load(fh)
    with open(os.path.join(args.workdir, "crawl", "index.json"), encoding="utf-8") as fh:
        index = json.load(fh)

    agent, limitations = load_agent_output(args.agent_output)
    page_types = agent.get("page_types") or {}
    suppressed, rejected = [], []

    findings = resolve_gates(list(det["findings"]), agent, graph, page_types, suppressed)
    findings += importance_vs_authority(graph, page_types, index)
    findings += validate_agent_findings(agent, set(graph["nodes"]), rejected)
    site_scope_urls = {graph.get("home_url"), index["base_url"], index["origin"]}
    findings = apply_pagerank_severity(findings, site_scope_urls)
    findings = dedupe(findings)

    findings.sort(key=lambda f: (-SEV_ORDER.index(f["severity"]),
                                 -(f.get("pagerank_mass_affected") or 0),
                                 f.get("key", "")))
    for i, f in enumerate(findings, start=1):
        f["id"] = "F-%03d" % i

    summary = {
        "total_findings": len(findings),
        "critical": sum(1 for f in findings if f["severity"] == "critical"),
        "high": sum(1 for f in findings if f["severity"] == "high"),
        "medium": sum(1 for f in findings if f["severity"] == "medium"),
        "low": sum(1 for f in findings if f["severity"] == "low"),
        "by_category": {
            c: sum(1 for f in findings if f.get("category") == c)
            for c in ("discoverability", "trust", "engagement")
        },
    }

    proactive = list(det.get("proactive", [])) + list(agent.get("proactive") or [])
    seen, prox = set(), []
    for p in proactive:
        if p.get("key") in seen:
            continue
        seen.add(p.get("key"))
        prox.append(p)

    actions = [
        {
            "rank": i,
            "finding_id": f["id"],
            "action": f["suggested_action"]["summary"],
            "priority": f["suggested_action"].get("priority", f["severity"]),
            "why_now": f["severity_reason"],
            "affects": f.get("affected_count", 0),
        }
        for i, f in enumerate(findings, start=1)
    ]

    if not page_types:
        limitations.append("No page-type classification was supplied, so gates that "
                           "depend on what a page is for were left unresolved and the "
                           "importance-vs-authority cross-check did not run.")
    if not (agent.get("tool_availability") or {}).get("web_search", False):
        limitations.append("Off-site corroboration was not verified in this run (no "
                           "web-search tool reported). Trust findings are based on "
                           "on-site evidence only.")
    if index["robots"].get("blocks_all"):
        limitations.append("robots.txt disallows crawling, so only the pages the rules "
                           "permitted were examined.")
    if len(index["pages"]) >= args.max_pages:
        limitations.append("The crawl hit its page cap (%d), so the graph is a "
                           "PageRank-ranked sample of the site rather than the whole "
                           "of it." % args.max_pages)

    report = {
        "site": index["base_url"],
        "audited_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "report_version": "1.0",
        "marketplace": {"name": "brand-ai-readiness-audit", "version": VERSION,
                        "entrypoint": SKILL},
        "summary": summary,
        "findings": [
            {
                "id": f["id"],
                "title": f["title"],
                "severity": f["severity"],
                "evidence": f["evidence"],
                "suggested_action": f["suggested_action"],
                "category": f.get("category"),
                "mechanism": f.get("mechanism"),
                "detection": f.get("detection"),
                "confidence": f.get("confidence"),
                "affected_urls": f.get("affected_urls", []),
                "affected_count": f.get("affected_count", 0),
                "pagerank_mass_affected": f.get("pagerank_mass_affected", 0.0),
                "scope": f.get("scope"),
                "severity_reason": f.get("severity_reason"),
                "produced_by": f.get("skill"),
                "data": f.get("data", {}),
            }
            for f in findings
        ],
        "suggested_actions_prioritised": actions,
        "proactive_recommendations": prox,
        "scores": {
            "discoverability": score(findings, "discoverability"),
            "trust": score(findings, "trust"),
            "engagement": score(findings, "engagement"),
            "method": "100 minus 25/12/5/2 per critical/high/medium/low finding in "
                      "that category, floored at 0. A comparison aid between runs of "
                      "the same site, not an absolute rating.",
        },
        "coverage": {
            "pages_crawled": len(index["pages"]),
            "pages_in_graph": graph["metrics"]["nodes"],
            "deep_checked_pages": len(graph["budget"]["deep_check_urls"]),
            "crawl_seconds": index["crawl_seconds"],
            "collect_seconds": det.get("collect_seconds"),
            "caps": index["caps"],
            "robots_respected": not args.ignore_robots,
            "read_only": True,
        },
        "graph_summary": graph["metrics"],
        "agent_adjudication": {
            "applied": bool(agent),
            "page_types_supplied": len(page_types),
            "gate_decisions": len(agent.get("gate_decisions") or {}),
            "agent_findings_accepted": sum(1 for f in findings
                                           if f.get("detection") == "agent"),
            "agent_findings_rejected": rejected,
            "findings_suppressed_by_gate": suppressed,
            "tool_availability": agent.get("tool_availability", {}),
        },
        "limitations": limitations,
    }

    payload = json.dumps(report, indent=2, ensure_ascii=False)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(payload)
        print("report written: %s" % args.out)
        print("  %d findings (%d critical, %d high, %d medium, %d low)"
              % (summary["total_findings"], summary["critical"], summary["high"],
                 summary["medium"], summary["low"]))
    else:
        print(payload)
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url")
    ap.add_argument("--workdir", required=True)
    ap.add_argument("--phase", choices=["collect", "finalize", "all"], default="all")
    ap.add_argument("--agent-output", default=None)
    ap.add_argument("--out", default=None)
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--max-depth", type=int, default=4)
    ap.add_argument("--crawl-budget-seconds", type=float, default=150.0)
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--timeout", type=float, default=8.0)
    ap.add_argument("--skip-crawl", action="store_true")
    ap.add_argument("--ignore-robots", action="store_true",
                    help="offline selftest only; never for a real audit")
    args = ap.parse_args(argv)

    if args.phase in ("collect", "all"):
        phase_collect(args)
    if args.phase in ("finalize", "all"):
        phase_finalize(args)
    return 0


if __name__ == "__main__":
    sys.exit(main())
