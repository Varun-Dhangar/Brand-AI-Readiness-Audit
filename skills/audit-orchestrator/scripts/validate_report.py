#!/usr/bin/env python3
"""
Validate an audit report against references/report-schema.json.

Uses the `jsonschema` package when it is installed; otherwise falls back to a
built-in check of the same required shape, so validation never depends on an
install. Exit code 0 = valid, 1 = invalid.

Usage:  python3 validate_report.py report.json [--quiet]
"""
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEMA = os.path.join(HERE, "..", "references", "report-schema.json")

SEV = {"critical", "high", "medium", "low"}
CATEGORIES = {"discoverability", "trust", "engagement"}


def fallback_validate(r):
    errs = []

    def need(cond, msg):
        if not cond:
            errs.append(msg)

    need(isinstance(r, dict), "report is not an object")
    if not isinstance(r, dict):
        return errs
    for key in ("site", "audited_at", "summary", "findings"):
        need(key in r, "missing required top-level field: %s" % key)
    need(isinstance(r.get("site"), str) and r.get("site"), "site must be a non-empty string")
    need(isinstance(r.get("audited_at"), str) and "T" in (r.get("audited_at") or ""),
         "audited_at must be an ISO-8601 timestamp string")

    s = r.get("summary")
    if not isinstance(s, dict):
        errs.append("summary must be an object")
    else:
        for key in ("total_findings", "critical", "high", "medium"):
            need(type(s.get(key)) is int and s[key] >= 0,
                 "summary.%s must be a non-negative integer" % key)

    fs = r.get("findings")
    if not isinstance(fs, list):
        errs.append("findings must be an array")
        return errs

    counts = {k: 0 for k in SEV}
    ids = set()
    for i, f in enumerate(fs):
        where = "findings[%d]" % i
        if not isinstance(f, dict):
            errs.append("%s is not an object" % where)
            continue
        for key in ("id", "title", "severity", "evidence", "suggested_action"):
            need(key in f, "%s missing required field: %s" % (where, key))
        need(isinstance(f.get("id"), str) and re.fullmatch(r"F-[0-9]{3,}", f["id"]),
             "%s.id must look like F-001" % where)
        if isinstance(f.get("id"), str):
            need(f.get("id") not in ids, "%s.id is duplicated (%s)" % (where, f.get("id")))
            ids.add(f.get("id"))
        need(isinstance(f.get("title"), str) and len(f["title"]) >= 3, "%s.title must contain at least 3 characters" % where)
        need(isinstance(f.get("severity"), str) and f["severity"] in SEV,
             "%s.severity must be one of %s" % (where, sorted(SEV)))
        if isinstance(f.get("severity"), str) and f["severity"] in counts:
            counts[f["severity"]] += 1
        need(isinstance(f.get("evidence"), str) and len(f.get("evidence", "")) >= 10,
             "%s.evidence must be a substantive string" % where)
        sa = f.get("suggested_action")
        if not isinstance(sa, dict):
            errs.append("%s.suggested_action must be an object" % where)
        else:
            need(isinstance(sa.get("summary"), str) and len(sa.get("summary", "")) >= 5,
                 "%s.suggested_action.summary must be a non-trivial string" % where)
            need(isinstance(sa.get("priority"), str) and sa["priority"] in SEV,
                 "%s.suggested_action.priority must be one of %s" % (where, sorted(SEV)))
        if "category" in f:
            need(isinstance(f["category"], str) and f["category"] in CATEGORIES,
                 "%s.category must be one of %s" % (where, sorted(CATEGORIES)))
        if "affected_urls" in f:
            need(isinstance(f["affected_urls"], list),
                 "%s.affected_urls must be an array" % where)

    if isinstance(s, dict):
        need(s.get("total_findings") == len(fs),
             "summary.total_findings (%s) does not equal len(findings) (%d)"
             % (s.get("total_findings"), len(fs)))
        if "low" in s:
            need(type(s["low"]) is int and s["low"] == counts["low"],
                 "summary.low does not match the findings")
        for k in ("critical", "high", "medium"):
            need(s.get(k) == counts[k],
                 "summary.%s (%s) does not match the findings (%d)"
                 % (k, s.get(k), counts[k]))
    return errs


def main(argv):
    if len(argv) < 2:
        print("usage: validate_report.py report.json [--quiet]")
        return 2
    quiet = "--quiet" in argv
    try:
        with open(argv[1], encoding="utf-8") as fh:
            report = json.load(fh)
    except (OSError, ValueError) as exc:
        print("INVALID: %s" % exc, file=sys.stderr)
        return 1

    errors, mode = [], "built-in"
    try:
        import jsonschema  # optional
        with open(SCHEMA, encoding="utf-8") as fh:
            schema = json.load(fh)
        v = jsonschema.Draft7Validator(schema)
        errors = ["%s: %s" % ("/".join(str(p) for p in e.path) or "(root)", e.message)
                  for e in v.iter_errors(report)]
        mode = "jsonschema"
        errors += fallback_validate(report)  # cross-field checks the schema cannot do
    except ImportError:
        errors = fallback_validate(report)

    if errors:
        print("INVALID (%s): %d problem(s)" % (mode, len(errors)))
        for e in errors[:40]:
            print("  - %s" % e)
        return 1
    if not quiet:
        print("VALID (%s): %d findings, %d critical / %d high / %d medium / %d low"
              % (mode, report["summary"]["total_findings"],
                 report["summary"]["critical"], report["summary"]["high"],
                 report["summary"]["medium"], sum(f["severity"] == "low" for f in report["findings"])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
