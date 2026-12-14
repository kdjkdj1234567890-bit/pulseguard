"""Output formats: terminal, JSON, SARIF 2.1.0 and a self-contained HTML report."""

from __future__ import annotations

import datetime as _dt
import html
import json
import os

from .model import SEVERITY_LABEL, SEVERITY_ORDER, Finding
from .scanner import ScanResult
from .trace import Slo, TraceReport, verdict

C = {
    "reset": "\033[0m",
    "dim": "\033[2m",
    "bold": "\033[1m",
    "red": "\033[31m",
    "yellow": "\033[33m",
    "cyan": "\033[36m",
    "green": "\033[32m",
    "magenta": "\033[35m",
}
SEV_COLOR = {"error": C["red"], "warning": C["yellow"], "info": C["cyan"]}


def _use_color() -> bool:
    return os.environ.get("NO_COLOR") is None and os.isatty(1)


def paint(text: str, key: str) -> str:
    if not _use_color():
        return text
    return f"{C[key]}{text}{C['reset']}"


def terminal(res: ScanResult, verbose: bool = False) -> str:
    lines: list[str] = []
    by_file: dict[str, list[Finding]] = {}
    for f in res.findings:
        by_file.setdefault(f.path, []).append(f)

    for path, findings in by_file.items():
        rel = os.path.relpath(path)
        lines.append("")
        lines.append(paint(rel, "bold"))
        for f in findings:
            color = SEV_COLOR.get(f.severity, "")
            tag = f"{f.rule_id} {SEVERITY_LABEL[f.severity]:<5}"
            head = f"  {f.line:>5}:{f.col:<3} {tag}  {f.message}"
            lines.append(paint(head, color) if _use_color() else head)
            if f.snippet:
                lines.append(paint(f"         | {f.snippet.strip()}", "dim"))
            if verbose or f.severity == "error":
                for chunk in _wrap(f.detail, 96):
                    lines.append(paint(f"         {chunk}", "dim"))
                if f.fix:
                    lines.append(f"         fix: {f.fix}")
            if f.suggestion:
                lines.append(paint(f"         patch: {f.suggestion.splitlines()[0]}", "green"))

    counts = res.counts()
    summary = (
        f"\n{res.files_scanned} files scanned | "
        f"{counts.get('error', 0)} errors | {counts.get('warning', 0)} warnings | {counts.get('info', 0)} info"
    )
    lines.append(paint(summary, "bold" if res.findings else "green"))
    if res.errors:
        lines.append(paint(f"{len(res.errors)} parser errors (see --json)", "yellow"))
    if not res.findings:
        lines.append("no QNX real-time hazards found by the enabled rules")
    return "\n".join(lines)


def _wrap(text: str, width: int) -> list[str]:
    words, out, line = text.split(), [], ""
    for w in words:
        if len(line) + len(w) + 1 > width:
            out.append(line)
            line = w
        else:
            line = f"{line} {w}".strip()
    if line:
        out.append(line)
    return out


def to_json(res: ScanResult) -> str:
    return json.dumps(
        {
            "tool": "pulseguard",
            "version": "1.0.0",
            "root": res.root,
            "files_scanned": res.files_scanned,
            "counts": res.counts(),
            "findings": [f.to_dict() for f in res.findings],
            "errors": res.errors,
        },
        indent=2,
    )


def to_sarif(res: ScanResult, tool_version: str = "1.0.0") -> str:
    from .rules import all_rules

    rules = all_rules()
    rule_index = {r.id: i for i, r in enumerate(rules)}
    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "pulseguard",
                        "version": tool_version,
                        "informationUri": "https://github.com/kdjkdj1234567890-bit/pulseguard",
                        "rules": [
                            {
                                "id": r.id,
                                "name": r.title.replace(" ", ""),
                                "shortDescription": {"text": r.title},
                                "fullDescription": {"text": r.why},
                                "help": {"text": r.fix},
                                "defaultConfiguration": {"level": {"error": "error", "warning": "warning", "info": "note"}[r.severity]},
                            }
                            for r in rules
                        ],
                    }
                },
                "results": [
                    {
                        "ruleId": f.rule_id,
                        "ruleIndex": rule_index.get(f.rule_id, 0),
                        "level": {"error": "error", "warning": "warning", "info": "note"}[f.severity],
                        "message": {"text": f.message},
                        "locations": [
                            {
                                "physicalLocation": {
                                    "artifactLocation": {"uri": f.path},
                                    "region": {"startLine": f.line, "startColumn": f.col},
                                }
                            }
                        ],
                    }
                    for f in res.findings
                ],
            }
        ],
    }
    return json.dumps(sarif, indent=2)


_PAGE = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<title>{title}</title>
<style>
:root {{ color-scheme: dark; }}
body {{ margin:0; background:#0d1117; color:#c9d1d9; font:14px/1.5 ui-monospace,SFMono-Regular,Menlo,monospace; }}
header {{ padding:24px 32px; border-bottom:1px solid #21262d; background:#010409; }}
h1 {{ margin:0 0 4px; font-size:20px; color:#e6edf3; }}
h2 {{ font-size:15px; margin:28px 32px 8px; color:#e6edf3; }}
.meta {{ color:#8b949e; font-size:12px; }}
main {{ padding:8px 32px 40px; }}
table {{ border-collapse:collapse; width:100%; margin:8px 0 24px; }}
th,td {{ text-align:left; padding:6px 10px; border-bottom:1px solid #21262d; vertical-align:top; }}
th {{ color:#8b949e; font-weight:600; font-size:12px; text-transform:uppercase; }}
.sev-error {{ color:#f85149; }} .sev-warning {{ color:#d29922; }} .sev-info {{ color:#58a6ff; }}
.rule {{ color:#8b949e; }}
pre {{ margin:4px 0; padding:8px 10px; background:#161b22; border-left:3px solid #30363d; overflow-x:auto; }}
.kpi {{ display:flex; gap:28px; flex-wrap:wrap; margin:12px 0 8px; }}
.kpi div {{ background:#161b22; border:1px solid #21262d; border-radius:8px; padding:10px 16px; min-width:130px; }}
.kpi b {{ display:block; font-size:22px; color:#e6edf3; }}
.pass {{ color:#3fb950; font-weight:700; }} .fail {{ color:#f85149; font-weight:700; }}
.bar {{ height:10px; background:#58a6ff; }}
footer {{ color:#484f58; font-size:11px; padding:0 32px 32px; }}
</style></head><body>
<header><h1>{title}</h1><div class="meta">{subtitle}</div></header>
<main>{body}</main>
<footer>pulseguard 1.0.0 &middot; generated {stamp}</footer>
</body></html>
"""


def scan_html(res: ScanResult, title: str = "pulseguard scan report") -> str:
    counts = res.counts()
    kpi = (
        f'<div class="kpi">'
        f"<div>files<b>{res.files_scanned}</b></div>"
        f'<div>errors<b class="sev-error">{counts.get("error", 0)}</b></div>'
        f'<div>warnings<b class="sev-warning">{counts.get("warning", 0)}</b></div>'
        f'<div>info<b class="sev-info">{counts.get("info", 0)}</b></div>'
        f"</div>"
    )
    rows = []
    for f in res.findings:
        rows.append(
            "<tr>"
            f'<td class="sev-{f.severity}">{SEVERITY_LABEL[f.severity]}</td>'
            f'<td class="rule">{f.rule_id}</td>'
            f"<td>{html.escape(os.path.relpath(f.path))}:{f.line}</td>"
            f"<td>{html.escape(f.message)}<pre>{html.escape(f.snippet.strip())}</pre>"
            f'<div class="meta">{html.escape(f.detail)}</div></td>'
            f"<td>{html.escape(f.fix)}</td>"
            "</tr>"
        )
    body = kpi
    body += "<h2>Findings</h2>"
    if rows:
        body += (
            "<table><thead><tr><th>sev</th><th>rule</th><th>location</th><th>finding</th><th>fix</th></tr></thead>"
            "<tbody>" + "".join(rows) + "</tbody></table>"
        )
    else:
        body += '<p class="pass">No hazards found by the enabled rules.</p>'
    return _PAGE.format(
        title=title,
        subtitle=f"root: {html.escape(res.root)} &middot; {res.files_scanned} files",
        body=body,
        stamp=_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
    )


def trace_html(rep: TraceReport, slo: Slo, title: str = "pulseguard probe report") -> str:
    ok, reasons = verdict(rep, slo)
    hist = rep.histogram()
    peak = max((h[2] for h in hist), default=1) or 1
    bars = "".join(
        f'<tr><td class="rule">{low/1000:.0f}–{high/1000:.0f} µs</td>'
        f'<td style="width:70%"><div class="bar" style="width:{count/peak*100:.1f}%"></div></td>'
        f"<td>{count}</td></tr>"
        for low, high, count in hist
    )
    states = rep.states()
    state_rows = "".join(f"<tr><td class='rule'>{k}</td><td>{v}</td></tr>" for k, v in sorted(states.items()))
    body = f"""
<div class="kpi">
  <div>ticks<b>{rep.count}</b></div>
  <div>period<b>{rep.period_ns()/1000:.3f} ms</b></div>
  <div>p50 late<b>{rep.percentile(50)/1000:.1f} µs</b></div>
  <div>p99 late<b>{rep.percentile(99)/1000:.1f} µs</b></div>
  <div>max late<b>{rep.percentile(100)/1000:.1f} µs</b></div>
  <div>WCET<b>{rep.exec_wcet()/1000:.1f} µs</b></div>
  <div>misses<b>{states.get('MISS',0)+states.get('SAFESTOP',0)}</b></div>
  <div>stalls<b>{rep.stalls()}</b></div>
</div>
<h2>Verdict against the {slo.name} profile</h2>
<p class="meta">{html.escape(slo.note)}</p>
<p class="{'pass' if ok else 'fail'}">{'PASS' if ok else 'FAIL'}: {"all SLO checks met" if ok else "; ".join(html.escape(r) for r in reasons)}</p>
<h2>Wake-up lateness distribution</h2>
<table><tbody>{bars}</tbody></table>
<h2>Tick states</h2>
<table><tbody>{state_rows}</tbody></table>
<h2>Worst ticks</h2>
<table><thead><tr><th>seq</th><th>late µs</th><th>exec µs</th><th>state</th><th>note</th></tr></thead><tbody>
{''.join(f"<tr><td>{t.seq}</td><td>{t.late_ns/1000:.1f}</td><td>{t.exec_ns/1000:.1f}</td><td>{t.state}</td><td>{html.escape(t.extra)}</td></tr>" for t in rep.worst_ticks())}
</tbody></table>
"""
    return _PAGE.format(
        title=title,
        subtitle=f"trace: {html.escape(rep.path)} &middot; SLO: period {slo.period_ns/1e6:.2f} ms, budget {slo.budget_ns/1000:.0f} µs, p99 late ≤ {slo.max_late_ns/1000:.0f} µs",
        body=body,
        stamp=_dt.datetime.now().strftime("%Y-%m-%d %H:%M"),
    )
