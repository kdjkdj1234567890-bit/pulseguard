"""Scheduling rules: priority inversion and work that does not belong in the RT band."""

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

RT_SETUP = ("pthread_setschedparam", "sched_setscheduler", "SchedCtl", "ThreadCtl")

BLOCKING_IO = (
    "printf",
    "fprintf",
    "vprintf",
    "vfprintf",
    "fopen",
    "fread",
    "fwrite",
    "fclose",
    "fputc",
    "fputs",
    "puts",
    "putchar",
    "write",
    "read",
    "open",
    "close",
    "socket",
    "connect",
    "send",
    "recv",
    "sync",
    "rename",
    "remove",
    "mkfifo",
    "stat",
    "lstat",
)


def _rt_functions(sf: SourceFile) -> list:
    """Functions that put themselves in the real-time band."""
    found = []
    for fn in function_definitions(sf):
        body = fn.child_by_field_name("body")
        if body is None:
            continue
        for call in iter_calls(sf, body, RT_SETUP):
            if contains_identifier(sf, call, "SCHED_FIFO") or contains_identifier(sf, call, "SCHED_RR"):
                found.append(fn)
                break
    return found


def _check_blocking_io_in_rt(sf: SourceFile) -> list[Finding]:
    out: list[Finding] = []
    for fn in _rt_functions(sf):
        body = fn.child_by_field_name("body")
        name = function_name(sf, fn)
        for call in iter_calls(sf, body, BLOCKING_IO):
            out.append(
                RULE_BLOCKING_IO.finding(
                    sf,
                    call,
                    f"file/socket I/O inside the real-time function '{name}': the RT thread blocks on a driver thread",
                    "In a microkernel every open/read/write/printf is a message to another process (io-blk, "
                    "devc-*, a filesystem). That server can be preempted, can page, or can be busy, so the "
                    "RT thread waits behind a thread whose priority it cannot see. This is the classic "
                    "unbounded priority inversion of QNX systems and why field units show one 40 ms spike "
                    "per hour with no pattern.",
                    "Log from a lower-priority thread: the RT thread copies a fixed-size record into a lock-free "
                    "ring buffer and a prio 10 logger does the I/O. Never printf in the loop.",
                )
            )
    return out


RULE_BLOCKING_IO = register(
    Rule(
        id="PG011",
        title="Blocking I/O inside the real-time thread",
        severity="error",
        why=(
            "File, socket and printf I/O are messages to another process; the RT thread waits on a thread "
            "whose priority it cannot control."
        ),
        fix="Move I/O to a lower-priority logger fed by a lock-free ring buffer.",
        check=_check_blocking_io_in_rt,
    )
)


def _mutex_attr_has_pi(sf: SourceFile, attr_ident: str, tree_root) -> bool:
    for call in iter_calls(sf, tree_root, ("pthread_mutexattr_setprotocol",)):
        args = call_args(call)
        if len(args) >= 2 and attr_ident and attr_ident in sf.text(args[0]):
            if contains_identifier(sf, args[1], "PTHREAD_PRIO_INHERIT"):
                return True
    return False


def _check_mutex_pi(sf: SourceFile) -> list[Finding]:
    out: list[Finding] = []
    if not _rt_functions(sf) and not any(x in sf.data.decode("utf-8", "replace") for x in ("SCHED_FIFO", "SCHED_RR")):
        return out

    for call in iter_calls(sf, sf.root, ("pthread_mutex_init",)):
        args = call_args(call)
        if len(args) < 2:
            continue
        attr = sf.text(args[1]).strip()
        if attr not in {"NULL", "0", "(NULL)"}:
            if _mutex_attr_has_pi(sf, attr, sf.root):
                continue
            if "pthread_mutexattr_setprotocol" in sf.data.decode("utf-8", "replace"):
                continue
        out.append(
            RULE_NO_PI_MUTEX.finding(
                sf,
                call,
                "mutex without PTHREAD_PRIO_INHERIT in a real-time process: a low-priority holder blocks the loop",
                "QNX does not inherit priority through a plain mutex. When a prio 20 logger holds this mutex "
                "and the prio 60 control thread tries to take it, the control thread waits while every "
                "prio 30..59 thread runs first: an unbounded inversion that shows up as one long deadline "
                "miss per log flush. Real deployments fix this by accident with a global 'prio 63 everything' "
                "policy, which then hides genuine overload.",
                "Initialise the mutex with an attribute object and pthread_mutexattr_setprotocol(&attr, "
                "PTHREAD_PRIO_INHERIT); resource managers get it for free via iofunc attributes.",
            )
        )
    return out


RULE_NO_PI_MUTEX = register(
    Rule(
        id="PG007",
        title="Mutex without priority inheritance",
        severity="warning",
        why=(
            "QNX does not inherit priority through a plain mutex; a low-priority holder lets every middle "
            "priority thread run before the RT waiter."
        ),
        fix="Use pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT) for mutexes touched by RT code.",
        check=_check_mutex_pi,
    )
)


def _check_sched_vs_channel(sf: SourceFile) -> list[Finding]:
    """RT thread that receives messages: server runs at client priority, so a hostile client can slow the loop."""
    out: list[Finding] = []
    for fn in _rt_functions(sf):
        body = fn.child_by_field_name("body")
        if body is None:
            continue
        for call in iter_calls(sf, body, ("MsgReceive", "MsgReceivePulse")):
            out.append(
                RULE_CLIENT_PRIO_BOOST.finding(
                    sf,
                    call,
                    "the RT thread itself receives messages: any client can raise it to its own priority",
                    "In QNX a server runs at the priority of the client it is serving. If the thread that owns "
                    "the 1 kHz deadline also serves MsgReceive(), a chatty or high-priority client can make the "
                    "loop run early and long, and a low-priority client is ignored. Keep the deadline owner "
                    "deaf to clients: hand work to it through a pulse the loop consumes on its own schedule.",
                    "Move message servicing into a separate lower-priority thread and let the control loop own "
                    "only its tick pulse.",
                )
            )
    return out


RULE_CLIENT_PRIO_BOOST = register(
    Rule(
        id="PG013",
        title="Deadline owner also acts as a message server",
        severity="info",
        why="A QNX server runs at the client's priority, so serving messages changes the control loop's timing.",
        fix="Serve messages on a separate thread and let the control loop consume only its tick pulse.",
        check=_check_sched_vs_channel,
    )
)
