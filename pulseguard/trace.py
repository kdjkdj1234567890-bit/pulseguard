"""Analysis of the CSV trace written by libpulseguard (on QNX or on the host)."""

from __future__ import annotations

import csv
import statistics
from dataclasses import dataclass, field


@dataclass
class Tick:
    seq: int
    expected_ns: int
    actual_ns: int
    exec_ns: int
    state: str
    extra: str = ""

    @property
    def late_ns(self) -> int:
        return self.actual_ns - self.expected_ns


@dataclass
class TraceReport:
    path: str
    ticks: list[Tick] = field(default_factory=list)
    meta: dict[str, str] = field(default_factory=dict)

    @property
    def count(self) -> int:
        return len(self.ticks)

    def period_ns(self) -> int:
        if len(self.ticks) < 2:
            return 0
        deltas = [
            b.expected_ns - a.expected_ns for a, b in zip(self.ticks, self.ticks[1:]) if b.expected_ns > a.expected_ns
        ]
        return int(statistics.median(deltas)) if deltas else 0

    def latencies(self) -> list[int]:
        return [t.late_ns for t in self.ticks]

    def percentile(self, p: float) -> int:
        vals = sorted(self.latencies())
        if not vals:
            return 0
        k = (len(vals) - 1) * (p / 100.0)
        lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
        return int(vals[lo] + (vals[hi] - vals[lo]) * (k - lo))

    def states(self) -> dict[str, int]:
        out: dict[str, int] = {}
        for t in self.ticks:
            out[t.state] = out.get(t.state, 0) + 1
        return out

    def exec_wcet(self) -> int:
        return max((t.exec_ns for t in self.ticks), default=0)

    def worst_ticks(self, n: int = 5) -> list[Tick]:
        return sorted(self.ticks, key=lambda t: t.late_ns, reverse=True)[:n]

    def longest_gap(self) -> int:
        gaps = [b.actual_ns - a.actual_ns for a, b in zip(self.ticks, self.ticks[1:])]
        return max(gaps, default=0)

    def stalls(self, multiple: float = 2.0) -> int:
        """Ticks that arrived later than `multiple` periods after the previous one."""
        period = self.period_ns() or 1
        limit = period * multiple
        return sum(1 for a, b in zip(self.ticks, self.ticks[1:]) if b.actual_ns - a.actual_ns > limit)

    def histogram(self, buckets: int = 24) -> list[tuple[int, int, int]]:
        """Return (low_ns, high_ns, count) buckets over non-negative lateness."""
        vals = sorted(max(0, v) for v in self.latencies())
        if not vals:
            return []
        hi = vals[-1] or 1
        step = max(1, hi // buckets)
        out = []
        for i in range(buckets):
            low = i * step
            high = low + step
            count = sum(1 for v in vals if low <= v < high or (i == buckets - 1 and v >= low))
            out.append((low, high, count))
        return out


def load(path: str) -> TraceReport:
    rep = TraceReport(path=path)
    with open(path, newline="") as fh:
        rows = [line for line in fh if not line.startswith("#")]
    reader = csv.DictReader(rows)
    for row in reader:
        try:
            rep.ticks.append(
                Tick(
                    seq=int(row["seq"]),
                    expected_ns=int(row["expected_ns"]),
                    actual_ns=int(row["actual_ns"]),
                    exec_ns=int(row["exec_ns"]),
                    state=(row.get("state") or "OK").strip(),
                    extra=(row.get("extra") or "").strip(),
                )
            )
        except (KeyError, TypeError, ValueError):
            continue
    return rep


@dataclass
class Slo:
    name: str = "qnx"
    period_ns: int = 1_000_000
    budget_ns: int = 900_000
    max_late_ns: int = 200_000
    max_miss_ratio: float = 0.001
    max_wcet_ns: int = 900_000
    note: str = ""


PROFILES = {
    "qnx": Slo(
        name="qnx",
        period_ns=1_000_000,
        budget_ns=900_000,
        max_late_ns=200_000,
        max_miss_ratio=0.001,
        max_wcet_ns=900_000,
        note="design target for a 1 kHz loop on a QNX target with SCHED_FIFO",
    ),
    "host": Slo(
        name="host",
        period_ns=1_000_000,
        budget_ns=2_500_000,
        max_late_ns=8_000_000,
        max_miss_ratio=0.015,
        max_wcet_ns=15_000_000,
        note="CI runner without CAP_SYS_NICE: thresholds sit above the runner's own noise floor, "
        "so what is measured here is the effect of a code change, not a latency guarantee",
    ),
}


def verdict(rep: TraceReport, slo: Slo) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    states = rep.states()
    miss = states.get("MISS", 0) + states.get("SAFESTOP", 0)
    ratio = miss / rep.count if rep.count else 0.0
    if rep.period_ns() and abs(rep.period_ns() - slo.period_ns) > slo.period_ns * 0.05:
        reasons.append(f"period {rep.period_ns()} ns does not match the {slo.period_ns} ns profile")
    if rep.percentile(99) > slo.max_late_ns:
        reasons.append(f"p99 lateness {rep.percentile(99)/1000:.1f} us exceeds {slo.max_late_ns/1000:.0f} us")
    if ratio > slo.max_miss_ratio:
        reasons.append(f"miss ratio {ratio:.2%} exceeds {slo.max_miss_ratio:.2%}")
    if rep.exec_wcet() > slo.max_wcet_ns:
        reasons.append(f"WCET {rep.exec_wcet()/1000:.1f} us exceeds the {slo.max_wcet_ns/1000:.0f} us budget")
    return (not reasons), reasons
