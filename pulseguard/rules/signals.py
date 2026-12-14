"""Signal-handler rules. On QNX, signals are the delivery path every driver inherits."""

from __future__ import annotations

from ..model import Finding
from ..parser import (
    SourceFile,
    call_args,
    contains_identifier,
    function_definitions,
    function_name,
    iter_calls,
    walk,
)
from .base import Rule, register

UNSAFE_IN_HANDLER = (
    "printf",
    "fprintf",
    "sprintf",
    "snprintf",
    "malloc",
    "calloc",
    "realloc",
    "free",
    "MsgSend",
    "MsgSendPulse",
    "MsgReply",
    "pthread_mutex_lock",
    "pthread_mutex_unlock",
    "syslog",
    "open",
    "read",
    "write",
    "fopen",
)


def _handler_names(sf: SourceFile) -> dict[str, object]:
    """Names installed as signal handlers, with the installing node."""
    found: dict[str, object] = {}
    for call in iter_calls(sf, sf.root, ("signal", "sigaction", "SIGEV_SIGNAL_INIT", "sigaddset")):
        args = call_args(call)
        if not args:
            continue
        for arg in args:
            if arg.type == "identifier":
                name = sf.text(arg)
                if name in {"SIG_DFL", "SIG_IGN", "SIGEV_SIGNAL", "SIGEV_SIGNAL_INIT", "signal", "sigaction"}:
                    continue
                found.setdefault(name, call)
            elif arg.type == "unary_expression" and contains_identifier(sf, arg, "sa_handler"):
                found.setdefault(sf.text(arg), call)
    # sa_handler = my_handler
    for node in walk(sf.root):
        if node.type == "assignment_expression":
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left is None or right is None:
                continue
            if "sa_handler" in sf.text(left) or "sa_sigaction" in sf.text(left):
                if right.type == "identifier":
                    found.setdefault(sf.text(right), node)
    return found


def _check_signal_handler(sf: SourceFile) -> list[Finding]:
    out: list[Finding] = []
    handlers = _handler_names(sf)
    if not handlers:
        return out
    for fn in function_definitions(sf):
        name = function_name(sf, fn)
        install_node = handlers.get(name)
        if install_node is None:
            continue
        body = fn.child_by_field_name("body")
        if body is None:
            continue
        for call in iter_calls(sf, body, UNSAFE_IN_HANDLER):
            callee = sf.text(call.child_by_field_name("function") or call)
            out.append(
                RULE_UNSAFE_SIGNAL.finding(
                    sf,
                    call,
                    f"'{callee}' is not async-signal-safe but runs inside the signal handler '{name}'",
                    "A QNX signal handler runs on the stack of whichever thread receives the signal, "
                    "interrupting it mid-operation. printf takes a stdio lock, malloc takes the heap lock, "
                    "MsgSend blocks: if the interrupted thread held the same lock, the handler deadlocks the "
                    "whole process. The failure is intermittent and looks like a random hang under load.",
                    "Set a volatile sig_atomic_t flag in the handler and do the work on a normal thread; or "
                    "convert the notification to a pulse delivered to a channel.",
                )
            )
    return out


RULE_UNSAFE_SIGNAL = register(
    Rule(
        id="PG012",
        title="Non async-signal-safe call inside a signal handler",
        severity="error",
        why=(
            "A QNX signal handler runs on the interrupted thread's stack; taking a lock or blocking inside it "
            "can deadlock the process."
        ),
        fix="Set a sig_atomic_t flag (or send a pulse) in the handler and do the work on a thread.",
        check=_check_signal_handler,
    )
)
