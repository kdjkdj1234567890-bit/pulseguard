# The rule set

Every rule answers one question: *what will this line cost the deadline, and why can nobody see it?*
The fixtures pair (`tests/fixtures/PGxxx_bad.c` / `PGxxx_good.c`) is the contract — a rule that fires on
its good file is a bug in the rule, not in the code under review.

---

## PG001 — Periodic pulse silently coalesces (error)

```c
SIGEV_PULSE_INIT(&sev, coid, 60, PULSE_TICK, 0);
sev.sigev_notify_attributes = (void *)SIGEV_FLAG_OVERWRITE;
timer_settime(timer, TIMER_ABSTIME, &its, NULL);
```

With `SIGEV_FLAG_OVERWRITE`, a notification that expires while the previous pulse is still queued
replaces it. In a 1 kHz loop a 5 ms stall does not queue six ticks, it queues one: the loop keeps
running on a period it did not service, and the kernel reports success. `timer_getoverrun()` is the
only witness.

**Fix** — drop the flag and treat `timer_getoverrun() > 0` as a deadline miss that trips safe-stop.

## PG002 — Relative sleep used as the loop period (warning)

`delay()`, `sleep()`, `usleep()` and `nanosleep()` wait *from the call*. Every iteration therefore
costs period + work time, and the loop drifts against the plant. At 1 kHz a 50 µs body is a 5 % rate
error, which a PI controller integrates into a steady-state offset.

**Fix** — keep an absolute `CLOCK_MONOTONIC` deadline, add the period to it, arm `TIMER_ABSTIME` (or
receive with a timeout on the tick channel).

## PG003 — Wall clock as a timer/deadline source (warning)

`timer_create(CLOCK_REALTIME, ...)`, `TimerTimeout(..., CLOCK_REALTIME, ...)`,
`clock_nanosleep(CLOCK_REALTIME, ...)`.

QNX keeps `CLOCK_REALTIME` in step with the world: `settime()`, NTP and RTC sync all *step* it. A
deadline derived from it can jump backwards (never expires) or forwards (a burst of "missed" ticks).
`clock_gettime(CLOCK_REALTIME)` is **not** reported — stamping a log line with wall-clock time is
correct.

## PG004 — Message received but never answered (error)

`MsgSend()` blocks the sender until a reply, an error, or the death of the server. A receive loop with a
path that returns without `MsgReply()`/`MsgError()` leaves the client REPLY-blocked for ever; the
client's watchdog then trips safe-stop with no clue why. `MsgReceivePulse()` is excluded: a pulse has
nobody waiting for a reply.

## PG005 — Same pulse code/value from several sources (warning)

A pulse carries a code and a value, nothing else. Two sources that use the same literal pair are
indistinguishable at the receiver, so a handler cannot tell a timer tick from a fault notification.
Only literal pairs are compared; `code` as a variable is someone else's job.

## PG006 — Resource manager never answers unknown commands (error)

A `switch` on `dcmd` (or `msg->type`) without a `default:` leaves any command the driver does not know
unanswered — including future kernel or `io-blk` commands, and the diagnostic you will need in the
field.

## PG007 — Mutex without priority inheritance (warning)

QNX does not inherit priority through a plain mutex. When a prio 20 logger holds it and the prio 60
control thread waits, every prio 21…59 thread runs first: unbounded inversion, one long deadline miss
per log flush. Reported on `pthread_mutex_init(&m, NULL)` (or an attribute object with no
`PTHREAD_PRIO_INHERIT`) in a process that also raises a thread into `SCHED_FIFO`/`SCHED_RR`.

## PG008 — Timer delivered by thread creation (warning)

`SIGEV_THREAD_INIT` / `sigev_notify = SIGEV_THREAD` runs the notification on a thread per expiry. A
backlog becomes thread creation inside the band you are trying to protect. QNX gives you pulses so that
a timer costs a queue entry, not a thread.

## PG009 — Relative re-arm inside the tick handler (warning)

Re-arming a periodic timer with a relative interval restarts the period at the moment the handler
happens to call `timer_settime()`, so wake-up latency and work time are added to every period.

## PG010 — Pulse delivered at priority 0 (info)

The priority argument of `SIGEV_PULSE_INIT` is the priority the *receiver* is raised to on delivery.
With 0 the notification waits behind whatever the receiving thread is doing, and a 1 kHz tick arrives
late exactly when the system is busy — the opposite of what a watchdog needs.

## PG011 — Blocking I/O inside the real-time thread (error)

In a microkernel, `printf`/`open`/`read`/`write`/`socket` are messages to another process (`io-blk`,
`devc-*`, a filesystem). That server can be preempted, can be busy, and runs at a priority the RT thread
cannot control: the classic unbounded inversion that shows up as one 20 ms spike per hour.

**Fix** — the RT thread copies a fixed-size record into a lock-free ring buffer; a prio 10 logger does
the I/O.

## PG012 — Non async-signal-safe call inside a signal handler (error)

A QNX signal handler runs on the stack of whichever thread receives the signal, interrupting it
mid-operation. `printf` takes the stdio lock, `malloc` the heap lock, `MsgSend` blocks: if the
interrupted thread held the same lock, the process deadlocks. Intermittent, load-dependent, and it looks
like a random hang.

## PG013 — The deadline owner also acts as a message server (info)

In QNX a server runs at the priority of the client it is serving. If the thread that owns the 1 kHz
deadline also calls `MsgReceive()`, a chatty or high-priority client can make the loop run early and
long, while a low-priority client is ignored. Keep the deadline owner deaf to clients; hand work to it
through a pulse it consumes on its own schedule.

---

## Writing a new rule

1. Add `tests/fixtures/PGxxx_bad.c` and `PGxxx_good.c` first. The good file is the one that matters:
   it is the false-positive budget.
2. Implement `check(sf)` in the matching module under `pulseguard/rules/`, returning
   `RULE.finding(sf, node, message, detail, suggestion)`.
3. `pulseguard selftest` and `pulseguard explain PGxxx` should both read well before the rule ships.

Rules work on the tree-sitter C AST, not on regular expressions, so a call inside a macro, a `switch`
body or a nested initialiser is still seen with its real arguments.
