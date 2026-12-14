"""tree-sitter C parser wrapper and AST helpers used by the rules.

The helpers are deliberately small and text-oriented: a QNX rule should be
readable by an embedded engineer who wants to add the next rule, not only by
someone who knows tree-sitter.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Iterator, Sequence

import tree_sitter_c
from tree_sitter import Language, Node, Parser

C_LANGUAGE = Language(tree_sitter_c.language())

SOURCE_SUFFIXES = (".c", ".h", ".cc", ".cpp", ".cxx", ".hh", ".hpp")


def make_parser() -> Parser:
    return Parser(C_LANGUAGE)


for _ext in (".cc", ".cpp", ".cxx", ".hh", ".hpp"):
    # C++ files still parse usefully with the C grammar for the constructs
    # these rules look at (function calls, loops, switch bodies).
    pass


@dataclass
class SourceFile:
    path: str
    data: bytes
    tree: object
    root: Node

    def text(self, node: Node) -> str:
        return self.data[node.start_byte : node.end_byte].decode("utf-8", "replace")

    def line_text(self, row: int) -> str:
        lines = self.data.split(b"\n")
        if 0 <= row < len(lines):
            return lines[row].decode("utf-8", "replace")
        return ""


def parse_file(path: str) -> SourceFile:
    with open(path, "rb") as fh:
        data = fh.read()
    parser = make_parser()
    tree = parser.parse(data)
    return SourceFile(path=path, data=data, tree=tree, root=tree.root_node)


def iter_source_files(root: str) -> Iterator[str]:
    if os.path.isfile(root):
        yield root
        return
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in {".git", "build", "node_modules"})
        for name in sorted(filenames):
            if name.endswith(SOURCE_SUFFIXES):
                yield os.path.join(dirpath, name)


# --------------------------------------------------------------------------
# node helpers
# --------------------------------------------------------------------------


def walk(node: Node) -> Iterator[Node]:
    """Depth-first traversal over named nodes."""
    stack = [node]
    while stack:
        cur = stack.pop()
        yield cur
        stack.extend(reversed(cur.named_children))


def call_name(sf: SourceFile, node: Node) -> str:
    """Return the callee name of a call_expression (``a.b()`` -> ``b``)."""
    fn = node.child_by_field_name("function")
    if fn is None:
        return ""
    if fn.type == "identifier":
        return sf.text(fn)
    if fn.type == "field_expression":
        field = fn.child_by_field_name("field")
        if field is not None:
            return sf.text(field)
    return sf.text(fn)


def iter_calls(sf: SourceFile, node: Node, names: Sequence[str]) -> Iterator[Node]:
    wanted = set(names)
    for n in walk(node):
        if n.type == "call_expression":
            name = call_name(sf, n)
            if name in wanted:
                yield n


def call_args(node: Node) -> list[Node]:
    args = node.child_by_field_name("arguments")
    if args is None:
        return []
    return list(args.named_children)


def contains_identifier(sf: SourceFile, node: Node, name: str) -> bool:
    if node is None:
        return False
    for n in walk(node):
        if n.type in {"identifier", "type_identifier", "field_identifier"}:
            if sf.text(n) == name:
                return True
    return False


def enclosing_function(node: Node) -> Node | None:
    cur = node.parent
    while cur is not None:
        if cur.type == "function_definition":
            return cur
        cur = cur.parent
    return None


def function_name(sf: SourceFile, fn: Node) -> str:
    declarator = fn.child_by_field_name("declarator")
    if declarator is None:
        return "<anonymous>"
    for n in walk(declarator):
        if n.type in {"identifier", "field_identifier"}:
            return sf.text(n)
    return "<anonymous>"


def function_definitions(sf: SourceFile) -> list[Node]:
    return [n for n in walk(sf.root) if n.type == "function_definition"]


def enclosing_loop(node: Node) -> Node | None:
    cur = node.parent
    while cur is not None:
        if cur.type in {"for_statement", "while_statement", "do_statement"}:
            return cur
        if cur.type == "function_definition":
            return None
        cur = cur.parent
    return None


def snippet(sf: SourceFile, node: Node, pad: int = 0) -> str:
    row = node.start_point[0]
    lines = [sf.line_text(row + i) for i in range(-pad, pad + 1)]
    return "\n".join(line.rstrip() for line in lines if line)


def arg_text(sf: SourceFile, node: Node) -> str:
    return sf.text(node) if node is not None else ""
