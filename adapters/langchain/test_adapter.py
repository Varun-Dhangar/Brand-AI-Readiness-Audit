#!/usr/bin/env python3
"""
Offline test for the LangChain adapter. No API key, no network, no credentials.

    python3 adapters/langchain/test_adapter.py     # from the marketplace root

Runs the whole LangGraph pipeline against the local fixture site using the stub
model, and asserts the things that actually matter about an adapter:

  1. it produces a schema-valid report through the marketplace's own finalize
     phase - it does not invent its own report format;
  2. the page classifications it supplies reach the orchestrator, evidenced by
     the PageRank x page-type cross-check firing;
  3. gate decisions flow, and a declined gate suppresses its finding;
  4. an ungrounded finding is REJECTED by the orchestrator - the adapter cannot
     smuggle a model's guess into the report;
  5. the task cap samples across all three analyser skills rather than
     truncating whole skills away;
  6. nothing under skills/ imports langchain, langgraph or pydantic.

Skips cleanly (exit 0) when langchain-core is not installed.
"""
import json
import os
import re
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(ROOT, "tests"))


def check_isolation(failures):
    """The adapter must be deletable without affecting the marketplace."""
    # Imports, not mentions: "anthropic-ai" and "Claude-SearchBot" are crawler
    # user-agent strings the audit legitimately checks robots.txt for.
    banned = re.compile(
        r"^\s*(?:from|import)\s+(langchain|langgraph|pydantic|openai|anthropic)\b")
    for dirpath, _dirs, files in os.walk(os.path.join(ROOT, "skills")):
        for name in files:
            path = os.path.join(dirpath, name)
            with open(path, encoding="utf-8", errors="replace") as fh:
                for lineno, line in enumerate(fh, 1):
                    if banned.search(line):
                        failures.append(
                            "skills/ references an adapter dependency: %s:%d: %s"
                            % (os.path.relpath(path, ROOT), lineno, line.strip()[:90]))
    manifest = json.load(open(os.path.join(ROOT, "marketplace.json"), encoding="utf-8"))
    for skill in manifest["skills"]:
        if "adapter" in json.dumps(skill).lower():
            failures.append("marketplace.json entry mentions the adapter: %s"
                            % skill["id"])


def main():
    failures = []
    import importlib.util
    try:
        available = importlib.util.find_spec("langchain_core") is not None
    except (ImportError, ValueError):
        available = False
    if not available:
        print("SKIP: langchain-core is not installed. The marketplace does not "
              "need it; install adapters/langchain/requirements.txt to run this "
              "test.")
        check_isolation(failures)
        for f in failures:
            print("  - %s" % f)
        return 1 if failures else 0

    import fixture_server
    import make_fixture

    fixture_dir = tempfile.mkdtemp(prefix="lc_fixture_")
    httpd, base = fixture_server.serve(fixture_dir, 0)
    make_fixture.build(fixture_dir, base)
    workdir = tempfile.mkdtemp(prefix="lc_work_")
    report_path = os.path.join(workdir, "report.json")

    proc = subprocess.run(
        [sys.executable, os.path.join(HERE, "run.py"),
         "--url", base, "--workdir", workdir, "--out", report_path,
         "--model", "stub", "--max-pages", "30", "--crawl-budget-seconds", "45",
         "--max-tasks", "40"],
        capture_output=True, text=True, timeout=600)
    httpd.shutdown()
    stdout = proc.stdout
    print(stdout[-1200:])
    if proc.returncode != 0:
        print(proc.stderr[-2000:])
        failures.append("adapter run exited %d" % proc.returncode)
        report = {}
    else:
        with open(report_path, encoding="utf-8") as fh:
            report = json.load(fh)

    if report:
        adj = report.get("agent_adjudication", {})

        # 1. the marketplace's own validator, not ours
        v = subprocess.run(
            [sys.executable, os.path.join(ROOT, "skills", "audit-orchestrator",
                                          "scripts", "validate_report.py"),
             report_path], capture_output=True, text=True)
        if v.returncode != 0:
            failures.append("report failed the marketplace validator: %s" % v.stdout)

        # 2. classifications reached the cross-check
        if not adj.get("page_types_supplied"):
            failures.append("no page types reached the orchestrator")
        if not any("commercially important" in f["evidence"]
                   for f in report["findings"]):
            failures.append("the PageRank x page-type cross-check did not fire, so "
                            "the classifications were not actually used")

        # 3. gates flowed, and a declined gate suppressed its finding
        if not adj.get("gate_decisions"):
            failures.append("no gate decisions reached the orchestrator")
        if not adj.get("findings_suppressed_by_gate"):
            failures.append("a declined gate did not suppress its finding")

        # 4. the grounding probe was rejected and did not leak
        rejected = adj.get("agent_findings_rejected") or []
        if not any("never-crawled.invalid" in r.get("reason", "") for r in rejected):
            failures.append("the stub's deliberately ungrounded finding was NOT "
                            "rejected - the orchestrator's grounding check is not "
                            "protecting the report")
        if any(f["title"].startswith("Ungrounded") for f in report["findings"]):
            failures.append("the ungrounded probe finding leaked into the report")

        # 5. the cap samples across skills
        skills_seen = set(re.findall(r"^\s+([a-z-]+):[a-z-]+:\d+:", stdout, re.M))
        if len({"crawl-render-audit", "engagement-audit",
                "freshness-corroboration"} - skills_seen) > 0:
            failures.append("review tasks did not cover all three analyser skills: "
                            "saw %s" % sorted(skills_seen))

    # 6. isolation
    check_isolation(failures)

    if failures:
        print("\nADAPTER TEST FAILED:")
        for f in failures:
            print("  - %s" % f)
        return 1
    print("\nADAPTER TEST PASSED  (report: %s)" % report_path)
    return 0


if __name__ == "__main__":
    sys.exit(main())
