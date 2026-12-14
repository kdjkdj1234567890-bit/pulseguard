"""Scanner: run the rule set over a source tree and summarise the result."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from .model import SEVERITY_ORDER, Finding
from .parser import parse_file
from .rules import all_rules


@dataclass
class ScanResult:
    root: str
    files_scanned: int = 0
    findings: list[Finding] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        out = {"error": 0, "warning": 0, "info": 0}
        for f in self.findings:
            out[f.severity] = out.get(f.severity, 0) + 1
        return out

    def worst(self) -> int:
        return max((SEVERITY_ORDER.get(f.severity, 0) for f in self.findings), default=0)


SUPPRESSION = re.compile(r"pulseguard:\s*ignore\s+([A-Z0-9, ]+)(?:--|//)?\s*(.*)")


def _suppressed_lines(path: str) -> dict[int, tuple[set[str], str]]:
    """Map line -> (rule ids, reason) from `pulseguard: ignore PGxxx -- why` comments.

    A comment suppresses its own line and the line after it, which covers both
    ``stmt(); /* pulseguard: ignore PG011 -- reviewed */`` and a comment sitting
    above the statement.
    """
    out: dict[int, tuple[set[str], str]] = {}
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            for number, line in enumerate(fh, start=1):
                m = SUPPRESSION.search(line)
                if not m:
                    continue
                ids = {part.strip().upper() for part in m.group(1).replace(" ", ",").split(",") if part.strip()}
                reason = m.group(2).strip()
                out[number] = (ids, reason)
                if "ignore-next" in line:
                    out[number + 1] = (ids, reason)
    except OSError:
        return {}
    return out


def _apply_suppressions(findings: list[Finding]) -> list[Finding]:
    cache: dict[str, dict[int, tuple[set[str], str]]] = {}
    kept: list[Finding] = []
    for f in findings:
        if f.path not in cache:
            cache[f.path] = _suppressed_lines(f.path)
        rules = cache[f.path]
        hit = rules.get(f.line) or rules.get(f.line - 1)
        if hit and (f.rule_id in hit[0] or "*" in hit[0]):
            continue
        kept.append(f)
    return kept


def scan(root: str, min_severity: str = "info", only: list[str] | None = None, quiet: bool = False) -> ScanResult:
    from .parser import iter_source_files

    rules = [r for r in all_rules() if not only or r.id in only]
    result = ScanResult(root=root)
    for path in iter_source_files(root):
        try:
            sf = parse_file(path)
        except Exception as exc:  # a broken file must not stop an audit
            result.errors.append(f"{path}: {exc}")
            continue
        result.files_scanned += 1
        for rule in rules:
            try:
                result.findings.extend(rule.check(sf))
            except Exception as exc:
                result.errors.append(f"{path} [{rule.id}]: {exc}")
    result.findings = _apply_suppressions(result.findings)
    floor = SEVERITY_ORDER.get(min_severity, 0)
    result.findings = [
        f for f in result.findings if SEVERITY_ORDER.get(f.severity, 0) >= floor
    ]
    result.findings.sort(key=lambda f: f.sort_key())
    return result
