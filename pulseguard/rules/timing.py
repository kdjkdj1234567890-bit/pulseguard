"""Timing rules: how a QNX control loop loses deterministic behaviour."""

from __future__ import annotations

from ..model import Finding
from ..parser import (
    SourceFile,
    call_args,
    contains_identifier,
    enclosing_function,
    enclosing_loop,
    function_definitions,
    function_name,
    iter_calls,
    walk,
)
from .base import Rule, register

RT_SETUP_CALLS = (
    "pthread_setschedparam",
    "sched_setscheduler",
    "SchedCtl",
    "ThreadCtl",
)


def _file_has_rt_context(sf: SourceFile) -> bool:
    for node in walk(sf.root):
        if node.type == "call_expression":
            for n in iter_calls(sf, node, RT_SETUP_CALLS):
                if contains_identifier(sf, n, "SCHED_FIFO") or contains_identifier(sf, n, "SCHED_RR"):
                    return True
    return contains_identifier(sf, sf.root, "SCHED_FIFO")


def _check_overwrite(sf: SourceFile) -> list[Finding]:
    out: list[Finding] = []
    # 1) SIGEV_PULSE_INIT(&ev, coid, prio, code, value) + SIGEV_FLAG_OVERWRITE
    for call in iter_calls(sf, sf.root, ("SIGEV_PULSE_INIT", "SIGEV_PULSE_INIT_EXT", "SIGEV_SET_PULSE")):
        if contains_identifier(sf, call, "SIGEV_FLAG_OVERWRITE"):
            out.append(_overwrite_finding(sf, call, "pulse event"))
    # 2) ev.sigev_notify_attributes / sigev_notify flags assigned by hand
    for node in walk(sf.root):
        if node.type == "assignment_expression":
            left = node.child_by_field_name("left")
            right = node.child_by_field_name("right")
            if left is None or right is None:
                continue
            if "sigev_notify_attributes" in sf.text(left) and contains_identifier(
                sf, right, "SIGEV_FLAG_OVERWRITE"
            ):
                out.append(_overwrite_finding(sf, node, "pulse event"))
    return out


def _overwrite_finding(sf: SourceFile, node, what: str) -> Finding:
    return RULE_OVERWRITE.finding(
        sf,
        node,
        "SIGEV_FLAG_OVERWRITE is set on a periodic "
        + what
        + ": a tick that arrives while the previous pulse is still queued is dropped",
        "With SIGEV_FLAG_OVERWRITE the kernel collapses pending notifications. In a 1 kHz control loop a "
        "5 ms stall therefore does not queue six ticks, it queues one: the loop keeps running while "
        "the plant was never serviced, and no error is raised anywhere. Field symptom: 'the robot "
        "drifts for a moment after a load spike'.",
        "Remove SIGEV_FLAG_OVERWRITE and detect the backlog explicitly: call timer_getoverrun() (or count "
        "pulses) and treat overrun > 0 as a deadline miss that trips safe-stop.",
    )


RULE_OVERWRITE = register(
    Rule(
        id="PG001",
        title="Periodic pulse silently coalesces (tick loss)",
        severity="error",
        why=(
            "A QNX timer sigevent with SIGEV_FLAG_OVERWRITE replaces an undelivered pulse. The RTOS "
            "behaves exactly as documented, but the control loop loses whole periods without any "
            "observable error, so deadline misses are invisible until hardware misbehaves."
        ),
        fix=(
            "Drop SIGEV_FLAG_OVERWRITE from the periodic pulse and verify timer_getoverrun() == 0 each "
            "tick, or run the loop on an absolute CLOCK_MONOTONIC deadline and count skipped periods."
        ),
        check=_check_overwrite,
    )
)


def _check_delay_in_loop(sf: SourceFile) -> list[Finding]:
    out: list[Finding] = []
    timer_api = any(True for _ in iter_calls(sf, sf.root, ("timer_settime", "timer_create", "TimerTimeout")))
    if not timer_api and not _file_has_rt_context(sf):
        return out
    for call in iter_calls(sf, sf.root, ("delay", "sleep", "usleep", "nanosleep", "Sleep")):
        loop = enclosing_loop(call)
        if loop is None:
            continue
        out.append(
            RULE_DELAY_LOOP.finding(
                sf,
                call,
                "relative sleep inside a periodic loop: the period drifts by the work time of every iteration",
                "sleep()/delay() waits *from the moment it is called*, so each iteration adds the execution "
                "time of the loop body to the period. Under load the loop slowly desynchronises from the "
                "plant; at 1 kHz a 50 us body drifts 5%% of real time, which a PI controller integrates as "
                "a steady-state error.",
                "Use timer_settime() with TIMER_ABSTIME and add the fixed period to the deadline each round, "
                "or use MsgReceive with a timeout on the tick channel.",
            )
        )
    return out


RULE_DELAY_LOOP = register(
    Rule(
        id="PG002",
        title="Relative sleep used as the loop period",
        severity="warning",
        why=(
            "delay()/sleep()/usleep() wait relative to the call, so the loop period becomes "
            "period + work time and drifts against the plant."
        ),
        fix="Use an absolute CLOCK_MONOTONIC deadline (timer_settime TIMER_ABSTIME) or a channel receive timeout.",
        check=_check_delay_in_loop,
    )
)


TIMER_CLOCK_ARGS = {
    # call -> index of the clockid argument
    "timer_create": 0,
    "TimerTimeout": 1,
    "clock_nanosleep": 0,
}


def _check_realtime_clock(sf: SourceFile) -> list[Finding]:
    """A wall clock used as the source of deadlines, not as a timestamp.

    clock_gettime(CLOCK_REALTIME) is deliberately *not* reported: stamping an
    event with wall-clock time is correct and common. What breaks is deriving a
    period or a deadline from a clock that NTP can step.
    """
    out: list[Finding] = []
    for name, clock_index in TIMER_CLOCK_ARGS.items():
        for call in iter_calls(sf, sf.root, (name,)):
            args = call_args(call)
            if len(args) <= clock_index:
                continue
            if contains_identifier(sf, args[clock_index], "CLOCK_REALTIME"):
                out.append(
                RULE_REALTIME_CLOCK.finding(
                    sf,
                    call,
                    "CLOCK_REALTIME used for timing: an NTP step or a manual clock change jumps the timeline",
                    "QNX keeps CLOCK_REALTIME in step with the outside world: settime, NTP and RTC sync all "
                    "step it. Any interval or deadline derived from it can jump backwards (a deadline that "
                    "never expires) or forwards (a burst of 'missed' ticks). CLOCK_MONOTONIC cannot be stepped.",
                    "Use CLOCK_MONOTONIC for every interval, deadline and jitter measurement. Keep "
                    "CLOCK_REALTIME only for timestamps you show to a human.",
                )
            )
    return out


RULE_REALTIME_CLOCK = register(
    Rule(
        id="PG003",
        title="Wall clock used for a real-time interval",
        severity="warning",
        why="CLOCK_REALTIME can be stepped by NTP or settime(); intervals measured with it are not monotonic.",
        fix="Create timers and deadline sleeps on CLOCK_MONOTONIC; keep CLOCK_REALTIME for timestamps.",
        check=_check_realtime_clock,
    )
)


def _check_sigev_thread(sf: SourceFile) -> list[Finding]:
    out: list[Finding] = []
    for call in iter_calls(sf, sf.root, ("SIGEV_THREAD_INIT", "SIGEV_SIGNAL_INIT")):
        name = "SIGEV_THREAD_INIT" if "THREAD" in sf.text(call.child_by_field_name("function") or call) else ""
        if not name:
            continue
        out.append(
            RULE_SIGEV_THREAD.finding(
                sf,
                call,
                "SIGEV_THREAD on a periodic timer: every expiry is serviced on a thread, so bursts spawn threads",
                "With SIGEV_THREAD the notification is delivered by running the handler on a new thread. In a "
                "1 kHz loop a backlog becomes thread creation inside the RT band, which competes with the "
                "loop you are trying to protect. QNX gives you pulses and channels precisely so that a "
                "timer costs a queue entry, not a thread.",
                "Deliver a pulse (SIGEV_PULSE_INIT) to a channel and service it from the thread that owns "
                "the deadline.",
            )
        )
    for node in walk(sf.root):
        if node.type == "assignment_expression":
            right = node.child_by_field_name("right")
            left = node.child_by_field_name("left")
            if left is None or right is None:
                continue
            if "sigev_notify" in sf.text(left) and contains_identifier(sf, right, "SIGEV_THREAD"):
                out.append(
                    RULE_SIGEV_THREAD.finding(
                        sf,
                        node,
                        "sigev_notify = SIGEV_THREAD: each expiry is delivered on a thread",
                        "",
                        "Deliver a pulse to a channel instead and service it in the thread that owns the deadline.",
                    )
                )
    return out


RULE_SIGEV_THREAD = register(
    Rule(
        id="PG008",
        title="Timer delivered by thread creation",
        severity="warning",
        why="SIGEV_THREAD runs the notification handler on a thread per expiry, which competes with the RT band.",
        fix="Use SIGEV_PULSE_INIT and service the pulse on the thread that owns the deadline.",
        check=_check_sigev_thread,
    )
)


def _check_timer_rearm_in_handler(sf: SourceFile) -> list[Finding]:
    """timer_settime inside a pulse handler without TIMER_ABSTIME -> accumulating drift."""
    out: list[Finding] = []
    for fn in function_definitions(sf):
        name = function_name(sf, fn)
        if not any(name.endswith(sfx) for sfx in ("_handler", "_cb", "_tick", "_pulse", "_thread")):
            continue
        for call in iter_calls(sf, fn, ("timer_settime",)):
            args = call_args(call)
            # timer_settime(timerid, flags, new_value, old_value)
            if len(args) >= 2 and contains_identifier(sf, args[1], "TIMER_ABSTIME"):
                continue
            body = fn.child_by_field_name("body")
            if body is None or not any(True for _ in iter_calls(sf, body, ("MsgReceive", "MsgReceivePulse", "sigwaitinfo"))):
                continue
            out.append(
                RULE_REARM_DRIFT.finding(
                    sf,
                    call,
                    "timer re-armed with a relative interval from inside the handler: drift accumulates every period",
                    "Re-arming a periodic timer with a relative value restarts the period at the moment you "
                    "happen to call timer_settime(), so wake-up latency and work time are added to every "
                    "period. Use an absolute next deadline (deadline += period) so latency does not "
                    "accumulate.",
                    "Keep a CLOCK_MONOTONIC next-deadline variable, add the period to it, and arm with "
                    "TIMER_ABSTIME.",
                )
            )
    return out


RULE_REARM_DRIFT = register(
    Rule(
        id="PG009",
        title="Relative re-arm inside the tick handler",
        severity="warning",
        why="Re-arming with a relative interval inside the handler adds wake-up latency to every period.",
        fix="Add the period to an absolute CLOCK_MONOTONIC deadline and arm with TIMER_ABSTIME.",
        check=_check_timer_rearm_in_handler,
    )
)
