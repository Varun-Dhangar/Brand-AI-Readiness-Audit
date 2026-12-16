#!/usr/bin/env python3
"""
Offline end-to-end selftest. No network access required.

Serves the synthetic fixture site from tests/make_fixture.py on localhost, runs
the whole marketplace against it (collect -> simulated agent adjudication ->
finalize -> schema validation), and asserts that each planted defect is found
and that the agent-adjudication contract behaves: gates resolve, ungrounded
agent findings are rejected, and the PageRank/page-type cross-check fires.

    python3 tests/selftest.py            # from the marketplace root

Exit code 0 = pass.
"""
import json
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tests"))

import fixture_server  # noqa: E402
import make_fixture  # noqa: E402

ENTRY = os.path.join(ROOT, "skills", "audit-orchestrator", "scripts", "run_audit.py")
VALIDATOR = os.path.join(ROOT, "skills", "audit-orchestrator", "scripts",
                         "validate_report.py")

EXPECTED_KEYS = [
    "robots-blocks-ai-assistants",       # planted: GPTBot/ClaudeBot Disallow: /
    "js-render-gap",                     # planted: empty SPA shells
    "structured-data-invalid",           # planted: broken JSON-LD on /about
    "broken-internal-links",             # planted: link to /missing
    "unreachable-by-clicking",           # planted: /orphan only in sitemap
    "dead-end-pages",                    # planted: /deadend has no links out
    "pages-linked-only-from-boilerplate",  # planted: /pricing only in footer
    "stale-copyright-year",              # planted: (c) 2016
    "missing-mobile-viewport",           # planted: no viewport on /products/b
    "no-sameas-identity-links",          # planted: no sameAs anywhere
    "buried-high-value-pages",           # requires the PageRank x page-type join
]


def simulate_agent(tasks_path, out_path):
    """
    Stand-in for the executing LLM. It answers the tasks the way the SKILL.md
    tells a real agent to: classify pages, resolve gates, and raise judgement
    findings that cite supplied evidence. It also deliberately emits one
    ungrounded finding so the test proves the orchestrator rejects it.
    """
    with open(tasks_path, encoding="utf-8") as fh:
        tasks = json.load(fh)

    page_types = {}
    for t in tasks["tasks"]:
        if t["type"] != "page_type_classification":
            continue
        for p in t["payload"]["pages"]:
            url = p["url"]
            title = (p.get("title") or "").lower()
            if url.rstrip("/").endswith(("/pricing",)) or "pricing" in title:
                page_types[url] = {"type": "pricing", "commercial_importance": "high"}
            elif "/products/" in url:
                page_types[url] = {"type": "product", "commercial_importance": "high"}
            elif url.rstrip("/").endswith("/about"):
                page_types[url] = {"type": "about", "commercial_importance": "medium"}
            elif "contact" in title:
                page_types[url] = {"type": "contact", "commercial_importance": "high"}
            elif "/blog/" in url:
                page_types[url] = {"type": "article", "commercial_importance": "low"}
            else:
                page_types[url] = {"type": "homepage" if url.count("/") <= 3 else "other",
                                   "commercial_importance": "medium"}

    gate_decisions = {}
    for g in tasks.get("gates_to_resolve", []):
        gate = g["gate"]
        if "requires_agent_confirmation" in gate:
            # Confirm every gate except the alt-text one, to exercise suppression.
            confirmed = g["finding_key"] != "facts-locked-in-images"
            gate_decisions[g["finding_key"]] = {
                "confirmed": confirmed,
                "note": "reviewed against the supplied evidence",
            }

    known = set(page_types)
    out = {
        "page_types": page_types,
        "gate_decisions": gate_decisions,
        "tool_availability": {"web_search": False, "fetch": False},
        "findings": [
            {
                "key": "facts-not-stated-plainly",
                "title": "Product pages never state what the product is in text",
                "severity_base": "high",
                "category": "discoverability",
                "mechanism": "B",
                "evidence": "The served text of the product pages in the supplied "
                            "evidence contains no sentence describing the product; "
                            "the excerpt is empty apart from navigation labels.",
                "affected_urls": sorted(u for u in known if "/products/" in u),
                "confidence": "high",
                "suggested_action": {
                    "summary": "Server-render a one-paragraph product description "
                               "containing the product name, what it does and its "
                               "price.",
                    "priority": "high",
                    "details": "",
                    "verification": "Fetch the page with curl and confirm the "
                                    "description is present in the raw HTML.",
                },
            },
            {
                "key": "hallucinated-finding",
                "title": "The company was founded in 1998 and this is not stated",
                "severity_base": "high",
                "category": "trust",
                "mechanism": "D",
                "evidence": "Known from general knowledge.",
                "affected_urls": ["https://not-a-crawled-url.example/x"],
                "suggested_action": {"summary": "State the founding year.",
                                     "priority": "high"},
            },
        ],
        "proactive": [{
            "key": "publish-product-specs-as-text",
            "title": "Publish product specifications as HTML text",
            "rationale": "Specification tables are the most quotable thing a product "
                         "page can offer an assistant.",
            "priority": "medium", "effort": "low",
        }],
    }
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=2)
    return out


# Checks that must NOT fire on a well-built site. This is the false-positive
# test, and it is the one that matters most for "works on unseen sites".
MUST_NOT_FIRE_ON_CLEAN = [
    "site-unfetchable", "bot-wall-served-to-agents", "robots-blocks-all-crawlers",
    "robots-blocks-ai-assistants", "robots-blocks-search-engines",
    "js-render-gap", "thin-served-text", "structured-data-absent",
    "structured-data-invalid", "no-identity-schema-on-homepage",
    "missing-page-titles", "duplicate-page-titles", "missing-meta-descriptions",
    "missing-lang-attribute", "missing-h1-on-key-pages", "no-sitemap",
    "missing-canonical-tags", "canonical-points-off-site", "soft-404s",
    "no-sameas-identity-links", "no-independent-entity-anchor",
    "key-facts-absent-from-text", "pricing-page-without-prices",
    "stale-copyright-year", "undated-content", "content-appears-abandoned",
    "no-outbound-corroboration-trail", "unreachable-by-clicking", "orphan-pages",
    "dead-end-pages", "missing-mobile-viewport", "broken-internal-links",
    "no-consistent-global-navigation", "no-next-step-offered",
    "ambiguous-page-headline", "content-buried-deep", "slow-server-responses",
]


def collect_only(url, label, extra=()):
    """Run just the collect phase and return the deterministic finding keys."""
    wd = tempfile.mkdtemp(prefix="bar_%s_" % label)
    r = subprocess.run([sys.executable, ENTRY, "--url", url, "--workdir", wd,
                        "--phase", "collect", "--max-pages", "30",
                        "--crawl-budget-seconds", "45"] + list(extra),
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        print(r.stderr[-1500:])
        return wd, None, r
    with open(os.path.join(wd, "collect", "deterministic.json"), encoding="utf-8") as fh:
        det = json.load(fh)
    return wd, det, r


def test_clean_site(failures):
    """A well-built site must produce almost nothing."""
    d = tempfile.mkdtemp(prefix="bar_clean_fixture_")
    httpd, base = fixture_server.serve(d, 0)
    make_fixture.build_clean(d, base)
    wd, det, r = collect_only(base, "clean")
    httpd.shutdown()
    if det is None:
        failures.append("clean-site run failed: %s" % r.stderr[-300:])
        return
    keys = [f["key"] for f in det["findings"]]
    print("\nclean site: %d finding(s): %s" % (len(keys), ", ".join(keys) or "none"))
    for k in MUST_NOT_FIRE_ON_CLEAN:
        if k in keys:
            f = next(x for x in det["findings"] if x["key"] == k)
            failures.append("FALSE POSITIVE on the clean site: %s -- %s"
                            % (k, f["evidence"][:160]))
    high = [f["key"] for f in det["findings"]
            if f["severity_base"] in ("critical", "high")]
    if high:
        failures.append("clean site produced high/critical findings: %s" % high)


def test_bot_wall(failures):
    """A site behind an anti-bot wall must be reported as walled, and must NOT
    produce a cascade of findings about the pages nobody could read."""
    httpd, base = fixture_server.serve_challenge(0)
    wd, det, r = collect_only(base, "walled")
    httpd.shutdown()
    if det is None:
        failures.append("bot-wall run failed: %s" % r.stderr[-300:])
        return
    keys = [f["key"] for f in det["findings"]]
    print("bot-walled site: %d finding(s): %s" % (len(keys), ", ".join(keys)))
    if "bot-wall-served-to-agents" not in keys and "site-unfetchable" not in keys:
        failures.append("anti-bot wall was not reported")
    noise = [k for k in keys if k not in ("bot-wall-served-to-agents",
                                          "site-unfetchable", "no-sitemap")]
    if noise:
        failures.append("findings invented from behind the bot wall: %s" % noise)


def test_no_third_party_imports(failures):
    """
    The marketplace runs on the standard library alone. adapters/ may depend on
    whatever it likes; skills/ may not depend on anything, including adapters/.
    This is the property that makes the submission installable-free and the
    offline tests possible, so it is asserted rather than assumed.
    """
    import ast
    allowed = {
        "argparse", "collections", "concurrent", "dataclasses", "functools",
        "hashlib", "html", "http", "io", "json", "math", "os", "pathlib", "re",
        "ssl", "subprocess", "sys", "tempfile", "threading", "time", "typing",
        "urllib", "xml",
        "jsonschema",  # optional accelerator, imported inside a try/except
    }
    for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "skills")):
        for name in sorted(files):
            if not name.endswith(".py"):
                continue
            path = os.path.join(dirpath, name)
            with open(path, encoding="utf-8") as fh:
                tree = ast.parse(fh.read(), filename=path)
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
                    mods = [node.module]
                for mod in mods:
                    root_mod = mod.split(".")[0]
                    if root_mod not in allowed:
                        failures.append(
                            "skills/ imports a non-stdlib module: %s:%d imports %s"
                            % (os.path.relpath(path, ROOT), node.lineno, root_mod))
    print("stdlib-only check: skills/ imports nothing outside the standard library"
          if not failures else "")


def main():
    failures = []
    fixture_dir = tempfile.mkdtemp(prefix="bar_fixture_")
    workdir = tempfile.mkdtemp(prefix="bar_work_")
    httpd, base = fixture_server.serve(fixture_dir, 0)
    make_fixture.build(fixture_dir, base)
    print("fixture served at %s" % base)

    t0 = time.time()
    r = subprocess.run([sys.executable, ENTRY, "--url", base, "--workdir", workdir,
                        "--phase", "collect", "--max-pages", "30",
                        "--crawl-budget-seconds", "45"],
                       capture_output=True, text=True, timeout=180)
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr)
        return 1

    agent_path = os.path.join(workdir, "agent_output.json")
    simulate_agent(os.path.join(workdir, "collect", "agent_tasks.json"), agent_path)

    report_path = os.path.join(workdir, "report.json")
    r = subprocess.run([sys.executable, ENTRY, "--workdir", workdir,
                        "--phase", "finalize", "--agent-output", agent_path,
                        "--out", report_path], capture_output=True, text=True, timeout=120)
    print(r.stdout.strip())
    if r.returncode != 0:
        print(r.stderr)
        return 1
    elapsed = time.time() - t0

    r = subprocess.run([sys.executable, VALIDATOR, report_path],
                       capture_output=True, text=True)
    print(r.stdout.strip())
    if r.returncode != 0:
        failures.append("report failed schema validation")

    with open(report_path, encoding="utf-8") as fh:
        report = json.load(fh)
    found_keys = set()
    with open(os.path.join(workdir, "collect", "deterministic.json"),
              encoding="utf-8") as fh:
        det = json.load(fh)
    for f in det["findings"]:
        found_keys.add(f["key"])
    # buried-high-value-pages and agent findings only exist post-finalize
    for f in report["findings"]:
        for cand in EXPECTED_KEYS:
            if cand.replace("-", " ") in f["title"].lower():
                found_keys.add(cand)
    # match on the stable evidence instead of titles for the join-only finding
    if any("commercially important" in f["evidence"] for f in report["findings"]):
        found_keys.add("buried-high-value-pages")

    for key in EXPECTED_KEYS:
        if key not in found_keys:
            failures.append("planted defect not detected: %s" % key)

    adj = report["agent_adjudication"]
    if not adj["applied"]:
        failures.append("agent adjudication was not applied")
    if adj["agent_findings_accepted"] != 1:
        failures.append("expected exactly 1 accepted agent finding, got %d"
                        % adj["agent_findings_accepted"])
    if not adj["agent_findings_rejected"]:
        failures.append("the ungrounded agent finding was not rejected")
    if not any(s["key"] == "facts-locked-in-images"
               for s in adj["findings_suppressed_by_gate"]) and \
            "facts-locked-in-images" in found_keys:
        failures.append("gate rejection did not suppress the finding")
    if report["summary"]["total_findings"] != len(report["findings"]):
        failures.append("summary count disagrees with findings array")
    if not report["proactive_recommendations"]:
        failures.append("no proactive recommendations emitted")
    for f in report["findings"]:
        if not f["suggested_action"]["summary"]:
            failures.append("%s has no suggested action" % f["id"])

    httpd.shutdown()
    print("\ndefective site: %d findings, %.1fs end-to-end"
          % (len(report["findings"]), elapsed))

    test_clean_site(failures)
    test_bot_wall(failures)
    test_no_third_party_imports(failures)

    if failures:
        print("SELFTEST FAILED:")
        for f in failures:
            print("  - %s" % f)
        return 1
    print("SELFTEST PASSED")
    print("workdir: %s" % workdir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
