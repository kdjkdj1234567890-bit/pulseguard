"""Command line entry point: ``pulseguard scan | report | rules | explain | selftest``."""

from __future__ import annotations

import argparse
import json
import os
import sys

from . import reporters, scanner, trace
from .model import SEVERITY_ORDER
from .rules import all_rules
from .suggest import patch_for

VERSION = "1.0.0"


def _cmd_scan(args: argparse.Namespace) -> int:
    only = [r.strip().upper() for r in args.rules.split(",")] if args.rules else None
    res = scanner.scan(args.path, min_severity=args.min_severity, only=only)
    if args.json:
        print(reporters.to_json(res))
    elif args.sarif:
        print(reporters.to_sarif(res))
    else:
        print(reporters.terminal(res, verbose=args.verbose))
        if args.patch_file:
            _write_patches(res, args.patch_file)
    if args.html:
        with open(args.html, "w") as fh:
            fh.write(reporters.scan_html(res))
        if not (args.json or args.sarif):
            print(f"html report: {args.html}")
    if args.fail_on == "none":
        return 0
    floor = SEVERITY_ORDER[args.fail_on]
    return 1 if any(SEVERITY_ORDER.get(f.severity, 0) >= floor for f in res.findings) else 0


def _write_patches(res, path: str) -> None:
    chunks = []
    for finding in res.findings:
        try:
            src = open(finding.path).read()
        except OSError:
            continue
        diff = patch_for(finding, src)
        if diff:
            chunks.append(diff)
    if chunks:
        with open(path, "w") as fh:
            fh.write("".join(chunks))
        print(f"patch written: {path} ({len(chunks)} hunks)")


def _cmd_report(args: argparse.Namespace) -> int:
    rep = trace.load(args.trace)
    if args.profile:
        slo = trace.PROFILES[args.profile]
    else:
        slo = trace.Slo(
            name="custom",
            period_ns=int(args.period_ms * 1_000_000),
            budget_ns=int(args.budget_us * 1000),
            max_late_ns=int(args.max_late_us * 1000),
            max_miss_ratio=args.max_miss_ratio,
            max_wcet_ns=int(args.budget_us * 1000),
        )
    ok, reasons = trace.verdict(rep, slo)
    states = rep.states()
    if args.json:
        print(
            json.dumps(
                {
                    "trace": rep.path,
                    "ticks": rep.count,
                    "period_ns": rep.period_ns(),
                    "p50_late_ns": rep.percentile(50),
                    "p99_late_ns": rep.percentile(99),
                    "max_late_ns": rep.percentile(100),
                    "wcet_ns": rep.exec_wcet(),
                    "longest_gap_ns": rep.longest_gap(),
                    "stalls": rep.stalls(),
                    "states": states,
                    "profile": slo.name,
                    "pass": ok,
                    "reasons": reasons,
                },
                indent=2,
            )
        )
    else:
        print(f"trace      {rep.path}")
        print(f"profile    {slo.name}" + (f"  ({slo.note})" if slo.note else ""))
        print(f"ticks      {rep.count}  period {rep.period_ns()/1e6:.3f} ms")
        print(f"lateness   p50 {rep.percentile(50)/1000:.1f} us   p99 {rep.percentile(99)/1000:.1f} us   "
              f"max {rep.percentile(100)/1000:.1f} us")
        print(f"exec       WCET {rep.exec_wcet()/1000:.1f} us")
        print(f"stalls     {rep.stalls()} ticks landed >2 periods after their predecessor "
              f"(longest gap {rep.longest_gap()/1000:.1f} us)")
        print("states     " + "  ".join(f"{k}={v}" for k, v in sorted(states.items())))
        print(f"verdict    {'PASS' if ok else 'FAIL'}" + ("" if ok else ": " + "; ".join(reasons)))
    if args.html:
        with open(args.html, "w") as fh:
            fh.write(reporters.trace_html(rep, slo))
        if not args.json:
            print(f"html report: {args.html}")
    return 0 if ok else 1


def _cmd_rules(args: argparse.Namespace) -> int:
    if args.json:
        print(json.dumps([{"id": r.id, "title": r.title, "severity": r.severity} for r in all_rules()], indent=2))
        return 0
    print(f"{'id':<7}{'sev':<9}title")
    for r in all_rules():
        print(f"{r.id:<7}{r.severity:<9}{r.title}")
    return 0


def _cmd_explain(args: argparse.Namespace) -> int:
    for r in all_rules():
        if r.id.lower() == args.rule.lower():
            print(f"{r.id}  [{r.severity}]  {r.title}\n")
            print(f"why it matters:\n  {r.why}\n")
            print(f"fix:\n  {r.fix}")
            return 0
    print(f"unknown rule: {args.rule}", file=sys.stderr)
    return 2


def _cmd_selftest(args: argparse.Namespace) -> int:
    import unittest

    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    sys.path.insert(0, root)
    loader = unittest.TestLoader()
    suite = loader.discover(os.path.join(root, "tests"), pattern="test_*.py")
    result = unittest.TextTestRunner(verbosity=2 if args.verbose else 1).run(suite)
    return 0 if result.wasSuccessful() else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="pulseguard",
        description="Find QNX 8.0 real-time hazards in C source, and check measured deadline traces.",
    )
    p.add_argument("--version", action="version", version=f"pulseguard {VERSION}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("scan", help="statically scan C sources for QNX real-time hazards")
    s.add_argument("path", help="file or directory")
    s.add_argument("--min-severity", default="info", choices=["info", "warning", "error"])
    s.add_argument("--rules", default="", help="comma separated rule ids, e.g. PG001,PG007")
    s.add_argument("--json", action="store_true")
    s.add_argument("--sarif", action="store_true")
    s.add_argument("--html", default="")
    s.add_argument("--patch-file", default="", help="write a unified diff for mechanically fixable findings")
    s.add_argument("--fail-on", default="error", choices=["error", "warning", "none"])
    s.add_argument("-v", "--verbose", action="store_true")
    s.set_defaults(func=_cmd_scan)

    r = sub.add_parser("report", help="analyse a libpulseguard CSV trace")
    r.add_argument("trace")
    r.add_argument("--profile", choices=["qnx", "host"], default="",
                   help="qnx = 1 ms design target, host = CI noise floor (default: custom thresholds)")
    r.add_argument("--period-ms", type=float, default=1.0)
    r.add_argument("--budget-us", type=float, default=900.0)
    r.add_argument("--max-late-us", type=float, default=200.0)
    r.add_argument("--max-miss-ratio", type=float, default=0.001)
    r.add_argument("--html", default="")
    r.add_argument("--json", action="store_true")
    r.set_defaults(func=_cmd_report)

    ru = sub.add_parser("rules", help="list the rule set")
    ru.add_argument("--json", action="store_true")
    ru.set_defaults(func=_cmd_rules)

    e = sub.add_parser("explain", help="explain one rule")
    e.add_argument("rule")
    e.set_defaults(func=_cmd_explain)

    t = sub.add_parser("selftest", help="run the rule fixture suite")
    t.add_argument("-v", "--verbose", action="store_true")
    t.set_defaults(func=_cmd_selftest)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
