"""IPC rules: channel/pulse/message hazards that only show up at runtime."""

from __future__ import annotations

from collections import defaultdict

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


def _check_unanswered_receive(sf: SourceFile) -> list[Finding]:
    """A thread that receives messages but has no reply path leaves clients blocked."""
    out: list[Finding] = []
    for fn in function_definitions(sf):
        body = fn.child_by_field_name("body")
        if body is None:
            continue
        # MsgReceivePulse() consumes a pulse and returns an rcvid only for
        # MsgReceive(); a pulse has nobody waiting for a reply.
        receives = list(iter_calls(sf, body, ("MsgReceive", "MsgReceivev")))
        if not receives:
            continue
        replies = list(iter_calls(sf, body, ("MsgReply", "MsgReplyv", "MsgError", "MsgErrorConst")))
        if replies:
            continue
        name = function_name(sf, fn)
        out.append(
            RULE_UNANSWERED_RECV.finding(
                sf,
                receives[0],
                f"'{name}' receives messages but never replies: a sender stays REPLY-blocked with no timeout",
                "MsgSend() blocks the caller until the server replies, errors, or dies. A receive loop with "
                "no MsgReply()/MsgError() on some path leaves the client in REPLY state for ever; on QNX the "
                "client's own watchdog then fires and the system enters safe-stop with no clue why. This is "
                "the most common cause of 'the GUI froze' in a QNX system.",
                "Reply on every path, including unknown message types and error cases: MsgError(rcvid, ENOSYS) "
                "costs one line and turns a hang into a diagnosable error.",
            )
        )
    return out


RULE_UNANSWERED_RECV = register(
    Rule(
        id="PG004",
        title="Message received but never answered",
        severity="error",
        why=(
            "MsgSend() blocks the caller until a reply, an error, or server death. A receive path without "
            "a reply leaves clients REPLY-blocked for ever."
        ),
        fix="Call MsgReply() or MsgError(rcvid, ...) on every exit path of the receive loop.",
        check=_check_unanswered_receive,
    )
)


def _check_devctl_default(sf: SourceFile) -> list[Finding]:
    """switch (dcmd) without default: unknown devctl is never answered."""
    out: list[Finding] = []
    for node in walk(sf.root):
        if node.type != "switch_statement":
            continue
        cond = node.child_by_field_name("condition")
        body = node.child_by_field_name("body")
        if cond is None or body is None:
            continue
        cond_text = sf.text(cond)
        if not any(tok in cond_text for tok in ("dcmd", "dcmd->", "msg->type", "msg->type_id")):
            continue
        body_text = sf.text(body)
        if "default" in body_text:
            continue
        out.append(
            RULE_DEVCTL_DEFAULT.finding(
                sf,
                node,
                "devctl/message switch has no default branch: an unknown command is never answered",
                "A resource manager that only handles the commands it knows leaves any other client blocked "
                "in MsgSend() for ever, including future kernel or io-blk commands and the diagnostics you "
                "will need in the field. QNX's own resmgr template answers unknown dcmd with ENOTSUP.",
                "Add `default: return MsgError(rcvid, ENOTSUP);` (or the iofunc/io_devctl default handler) so "
                "unknown commands fail fast instead of hanging.",
            )
        )
    return out


RULE_DEVCTL_DEFAULT = register(
    Rule(
        id="PG006",
        title="Resource manager never answers unknown commands",
        severity="error",
        why="A devctl switch without a default branch leaves the client REPLY-blocked for ever.",
        fix="Add a default branch returning MsgError(rcvid, ENOTSUP) or call the iofunc default handler.",
        check=_check_devctl_default,
    )
)


def _is_int_literal(text: str) -> bool:
    t = text.strip().strip("()")
    if t.lower().startswith("0x"):
        return all(c in "0123456789abcdefABCDEFxX" for c in t)
    return t.isdigit()


def _check_pulse_collision(sf: SourceFile) -> list[Finding]:
    """Identical (code, value) pulse pairs from several sites are indistinguishable."""
    sites: dict[tuple[str, str], list] = defaultdict(list)
    for call in iter_calls(sf, sf.root, ("SIGEV_PULSE_INIT", "SIGEV_SET_PULSE", "MsgSendPulse")):
        args = call_args(call)
        if len(args) < 5:
            continue
        code = sf.text(args[3]).strip()
        value = sf.text(args[4]).strip()
        # Only compare literal pairs: a variable name shared by two call sites
        # says nothing about the value that arrives at the receiver.
        if not (_is_int_literal(code) and _is_int_literal(value)):
            continue
        if code in {"0", "(0)"} and value in {"0", "(0)"}:
            continue
        sites[(code, value)].append(call)
    out: list[Finding] = []
    for (code, value), calls in sites.items():
        if len(calls) < 2:
            continue
        out.append(
            RULE_PULSE_COLLISION.finding(
                sf,
                calls[-1],
                f"pulse (code={code}, value={value}) is delivered from {len(calls)} places: receivers cannot tell them apart",
                "A pulse carries exactly a code and a value. Two sources that use the same pair wake the same "
                "handler with the same arguments, so the loop cannot distinguish a timer tick from a fault "
                "notification. Give every source a distinct code (or a value that identifies the source) and "
                "keep a table of assigned pulse codes in the project.",
                "Assign a unique pulse code per source, e.g. #define PG_PULSE_TICK_PULSE (_PULSE_CODE_MINAVAIL + 1).",
            )
        )
    return out


RULE_PULSE_COLLISION = register(
    Rule(
        id="PG005",
        title="Pulse code/value pair used by several sources",
        severity="warning",
        why="Pulses carry only a code and a value; two sources with the same pair are indistinguishable to the receiver.",
        fix="Allocate a unique pulse code per source and keep the assignment table in the repository.",
        check=_check_pulse_collision,
    )
)


def _check_pulse_priority(sf: SourceFile) -> list[Finding]:
    """SIGEV_PULSE_INIT with priority 0 - the pulse is delivered at the receiving thread's priority."""
    out: list[Finding] = []
    for call in iter_calls(sf, sf.root, ("SIGEV_PULSE_INIT",)):
        args = call_args(call)
        if len(args) < 3:
            continue
        prio = sf.text(args[2]).strip()
        if prio not in {"0", "(0)", "SIGEV_PULSE_PRIO_INHERIT"}:
            continue
        if "SIGEV_PULSE_PRIO_INHERIT" in prio:
            continue
        out.append(
            RULE_PULSE_PRIO.finding(
                sf,
                call,
                "pulse priority 0: delivery does not raise the receiver, so a busy system delays the tick",
                "The priority argument of SIGEV_PULSE_INIT is the priority the *receiver* is raised to when "
                "the pulse is delivered. With 0 the notification waits behind whatever else the receiving "
                "thread is doing, and your 1 kHz tick arrives late exactly when the system is busy - the "
                "opposite of what a watchdog needs.",
                "Pass the control-loop priority (e.g. 60) or SIGEV_PULSE_PRIO_INHERIT so the tick preempts "
                "lower-priority work.",
            )
        )
    return out


RULE_PULSE_PRIO = register(
    Rule(
        id="PG010",
        title="Pulse delivered at priority 0",
        severity="info",
        why="With priority 0 a pulse cannot raise the receiving thread, so delivery waits behind other work.",
        fix="Pass the control-loop priority or SIGEV_PULSE_PRIO_INHERIT to SIGEV_PULSE_INIT.",
        check=_check_pulse_priority,
    )
)
