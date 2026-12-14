"""Finding model shared by every rule and reporter."""

from __future__ import annotations

from dataclasses import dataclass, asdict

SEVERITY_ORDER = {"info": 0, "warning": 1, "error": 2}
SEVERITY_LABEL = {"info": "INFO", "warning": "WARN", "error": "ERROR"}


@dataclass
class Finding:
    rule_id: str
    rule_title: str
    severity: str
    path: str
    line: int
    col: int
    message: str
    detail: str = ""
    fix: str = ""
    snippet: str = ""
    suggestion: str = ""

    def sort_key(self):
        return (-SEVERITY_ORDER.get(self.severity, 0), self.path, self.line, self.rule_id)

    def to_dict(self):
        d = asdict(self)
        d.pop("sort_key", None)
        return d
