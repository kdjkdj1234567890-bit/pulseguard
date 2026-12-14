"""Fixture tests: every rule must fire on its bad file and stay quiet on its good file."""

from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pulseguard.parser import parse_file  # noqa: E402
from pulseguard.rules import all_rules  # noqa: E402

FIXTURES = os.path.join(ROOT, "tests", "fixtures")


class RuleFixtures(unittest.TestCase):
    pass


for rule in all_rules():
        bad = os.path.join(FIXTURES, f"{rule.id}_bad.c")
        good = os.path.join(FIXTURES, f"{rule.id}_good.c")

        if os.path.exists(bad):

            def make_bad(rule_id=rule.id, path=bad):
                def test(self):
                    findings = [f for f in _run(rule_id, path) if f.rule_id == rule_id]
                    self.assertTrue(findings, f"{rule_id} did not fire on {os.path.basename(path)}")

                return test

            setattr(RuleFixtures, f"test_{rule.id}_fires", make_bad())

        if os.path.exists(good):

            def make_good(rule_id=rule.id, path=good):
                def test(self):
                    findings = [f for f in _run(rule_id, path) if f.rule_id == rule_id]
                    self.assertFalse(
                        findings,
                        f"{rule_id} false positive on {os.path.basename(path)}: {findings[0].message if findings else ''}",
                    )

                return test

            setattr(RuleFixtures, f"test_{rule.id}_quiet", make_good())


def _run(rule_id: str, path: str):
    sf = parse_file(path)
    rule = next(r for r in all_rules() if r.id == rule_id)
    return rule.check(sf)


class TraceMath(unittest.TestCase):
    def test_percentiles_and_verdict(self):
        import tempfile

        from pulseguard import trace

        rows = ["seq,expected_ns,actual_ns,exec_ns,state,extra"]
        for i in range(1, 1001):
            late = 50_000 if i != 500 else 12_000_000
            state = "SAFESTOP" if i == 500 else "OK"
            rows.append(f"{i},{i*1_000_000},{i*1_000_000+late},200000,{state},")
        with tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False) as fh:
            fh.write("\n".join(rows))
            path = fh.name
        rep = trace.load(path)
        self.assertEqual(rep.count, 1000)
        self.assertEqual(rep.period_ns(), 1_000_000)
        self.assertEqual(rep.percentile(100), 12_000_000)
        self.assertLess(rep.percentile(50), 100_000)
        self.assertEqual(rep.stalls(2.0), 1)
        # p99 hides a single 12 ms stall, which is exactly why pulseguard reports
        # stalls separately from percentiles.
        ok, reasons = trace.verdict(rep, trace.PROFILES["qnx"])
        self.assertTrue(ok, reasons)
        self.assertEqual(rep.stalls(2.0), 1)
        # A 2 ms threshold turns the same trace into a failure.
        strict = trace.Slo(name="strict", period_ns=1_000_000, budget_ns=900_000,
                           max_late_ns=200_000, max_miss_ratio=0.0005, max_wcet_ns=900_000)
        ok_strict, reasons_strict = trace.verdict(rep, strict)
        self.assertFalse(ok_strict)
        self.assertTrue(any("miss ratio" in r for r in reasons_strict))


if __name__ == "__main__":
    unittest.main()
