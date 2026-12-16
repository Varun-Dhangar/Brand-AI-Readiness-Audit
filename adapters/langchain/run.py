#!/usr/bin/env python3
"""
Run the brand-ai-readiness-audit marketplace headlessly, with LangChain supplying
the judgement half instead of a host agent.

    python3 adapters/langchain/run.py --url example.com --out report.json \
        --model anthropic:claude-sonnet-4-20250514

    # wiring check, no API key, no network beyond the audited site:
    python3 adapters/langchain/run.py --url example.com --out report.json --model stub

This is OPTIONAL. No skill imports it, the marketplace does not need it, and
deleting this directory changes nothing about the submission. It exists to show
that `collect/agent_tasks.json` is a real, provider-neutral interface: the same
contract a host agent fulfils can be fulfilled by a LangChain program, with no
change to any skill.

Install: pip install -r adapters/langchain/requirements.txt
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MARKETPLACE_ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))


def main(argv=None):
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", required=True)
    ap.add_argument("--out", default="report.json")
    ap.add_argument("--workdir", default=None,
                    help="default: ./_audit-<host>")
    ap.add_argument("--model", default=os.environ.get("AUDIT_MODEL", "stub"),
                    help="anthropic:<model> | openai:<model> | stub")
    ap.add_argument("--temperature", type=float, default=0.0)
    ap.add_argument("--max-pages", type=int, default=60)
    ap.add_argument("--crawl-budget-seconds", type=float, default=150.0)
    ap.add_argument("--max-tasks", type=int, default=14,
                    help="cap on LLM review calls (cost and latency control)")
    ap.add_argument("--concurrency", type=int, default=4)
    ap.add_argument("--no-graph", action="store_true",
                    help="run the same nodes sequentially, without langgraph")
    args = ap.parse_args(argv)

    import importlib.util
    try:
        available = importlib.util.find_spec("langchain_core") is not None
    except (ImportError, ValueError):
        available = False
    if not available:
        print("This adapter needs langchain-core:\n"
              "    pip install -r adapters/langchain/requirements.txt\n\n"
              "The marketplace itself has no such dependency - run it directly "
              "with:\n"
              "    python3 skills/audit-orchestrator/scripts/run_audit.py "
              "--url <URL> --workdir ./_audit --phase all --out report.json",
              file=sys.stderr)
        return 2

    from adjudicator import build_llm
    from graph import build_pipeline

    host = args.url.replace("https://", "").replace("http://", "").split("/")[0]
    workdir = args.workdir or os.path.join(".", "_audit-%s" % host.replace(":", "_"))

    if args.model == "stub":
        print("NOTE: --model stub answers from crude rules, not judgement. It "
              "verifies the pipeline; it does not produce a real audit.\n")

    llm = build_llm(args.model, args.temperature)
    pipeline = build_pipeline(use_graph=not args.no_graph)

    print("auditing %s  (model=%s, cap=%d pages)"
          % (args.url, args.model, args.max_pages))
    state = pipeline.invoke({
        "url": args.url,
        "workdir": workdir,
        "out": args.out,
        "marketplace_root": MARKETPLACE_ROOT,
        "llm": llm,
        "max_pages": args.max_pages,
        "max_tasks": args.max_tasks,
        "concurrency": args.concurrency,
        "crawl_budget_seconds": args.crawl_budget_seconds,
        "log": [],
    })

    report = state.get("report") or {}
    summary = report.get("summary", {})
    adj = report.get("agent_adjudication", {})
    print("\nreport: %s" % args.out)
    print("  %s findings — %s critical, %s high, %s medium, %s low"
          % (summary.get("total_findings"), summary.get("critical"),
             summary.get("high"), summary.get("medium"), summary.get("low")))
    print("  agent findings accepted: %s, rejected: %d, suppressed by gate: %d"
          % (adj.get("agent_findings_accepted"),
             len(adj.get("agent_findings_rejected") or []),
             len(adj.get("findings_suppressed_by_gate") or [])))
    for f in report.get("findings", [])[:5]:
        print("  %-6s %-8s %s" % (f["id"], f["severity"], f["title"]))
    if report.get("limitations"):
        print("  limitations: %d recorded" % len(report["limitations"]))
    return 0 if state.get("valid") else 1


if __name__ == "__main__":
    sys.exit(main())
