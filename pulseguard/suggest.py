"""Mechanical patch generation for the few rules where the fix is unambiguous."""

from __future__ import annotations

import difflib

from .model import Finding

# rule_id -> list of (literal to find, replacement)
SAFE_PATCHES: dict[str, list[tuple[str, str]]] = {
    "PG001": [
        (" | SIGEV_FLAG_OVERWRITE", ""),
        ("| SIGEV_FLAG_OVERWRITE", ""),
        ("SIGEV_FLAG_OVERWRITE | ", ""),
        ("SIGEV_FLAG_OVERWRITE", ""),
    ],
}


def patch_for(finding: Finding, source: str) -> str:
    """Return a unified diff that applies the rule's mechanical fix, or ''."""
    rules = SAFE_PATCHES.get(finding.rule_id)
    if not rules:
        return ""
    lines = source.splitlines(keepends=True)
    idx = finding.line - 1
    if idx < 0 or idx >= len(lines):
        return ""
    original = lines[idx]
    fixed = original
    for needle, repl in rules:
        if needle in fixed:
            fixed = fixed.replace(needle, repl, 1)
            break
    if fixed == original:
        return ""
    return "".join(
        difflib.unified_diff(
            [original],
            [fixed],
            fromfile=f"a/{finding.path}",
            tofile=f"b/{finding.path}",
            n=0,
        )
    )
