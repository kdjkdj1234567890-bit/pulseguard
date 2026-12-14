"""Rule base class and registry."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from ..model import Finding
from ..parser import SourceFile, snippet


@dataclass
class Rule:
    """One QNX real-time hazard rule.

    ``why`` explains the field failure the rule prevents. It is printed by
    ``pulseguard explain`` and included in HTML/SARIF output, because a lint
    finding that does not teach the mechanism gets suppressed by the team.
    """

    id: str
    title: str
    severity: str
    why: str
    fix: str
    check: Callable[[SourceFile], list]

    def finding(self, sf: SourceFile, node, message: str, detail: str = "", suggestion: str = "") -> Finding:
        row, col = node.start_point[0], node.start_point[1]
        return Finding(
            rule_id=self.id,
            rule_title=self.title,
            severity=self.severity,
            path=sf.path,
            line=row + 1,
            col=col + 1,
            message=message,
            detail=detail or self.why,
            fix=self.fix,
            snippet=snippet(sf, node),
            suggestion=suggestion,
        )


REGISTRY: dict[str, Rule] = {}


def register(rule: Rule) -> Rule:
    REGISTRY[rule.id] = rule
    return rule


def all_rules() -> list[Rule]:
    from . import timing, ipc, sched, signals  # noqa: F401  (import registers rules)

    return sorted(REGISTRY.values(), key=lambda r: r.id)
