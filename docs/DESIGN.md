# Design

## The boundary

```
                 ┌──────────────────────────────────────────────┐
   your loop →   │ src/examples/safety_loop.c                    │  portable C11
                 │   pg_tick_wait()  pg_probe_record()           │
                 ├──────────────────────────────────────────────┤
                 │ src/include/pg_platform.h                     │  the only OS boundary
                 ├───────────────────────┬──────────────────────┤
                 │ platform/qnx          │ platform/posix       │
                 │ channel + pulse +     │ absolute             │
                 │ absolute timer +      │ clock_nanosleep +    │
                 │ ClockCycles +         │ monotonic clock      │
                 │ TraceEvent            │                      │
                 └───────────────────────┴──────────────────────┘
```

Two implementations, one header, no `#ifdef __QNX__` inside the application. This is a deliberate
choice with two consequences:

* the host run exercises the same application code the target runs, so a change in loop logic is visible
  in CI without a QNX machine;
* the QNX file cannot quietly become a stub — it is the only implementation that exists for the target,
  and it is the one the submission points a reviewer at.

What the POSIX layer **models** rather than implements:

| QNX semantics | how the host layer reproduces it |
|---|---|
| `SIGEV_FLAG_OVERWRITE` collapses an undelivered tick | the next wait jumps to the newest period and reports how many whole periods were skipped |
| absolute timer deadlines | `clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, ...)` — the deadline does not move with the work time |
| pulse priority raises the receiver | not modelled; the host has no RT priorities (`SCHED_FIFO` returns `EPERM` without `CAP_SYS_NICE`) |
| server runs at client priority | not modelled |

The two rows that are *not* modelled are the reason `--profile host` exists and prints its own note: a
host run is a regression detector, not a latency guarantee. The 1 kHz design target (`--profile qnx`)
belongs to the target.

## The probe

One CSV line per period:

```
seq,expected_ns,actual_ns,exec_ns,state,extra
1,3551519005711,3551519073231,380,OK,
```

`expected_ns` is the deadline this tick was scheduled for (not the time the wait started), which is what
makes lateness meaningful: it separates "the loop woke up late" from "the loop's body ran long". The
reporter derives:

* `p50/p99/max` of `actual - expected`;
* WCET from `exec_ns`;
* **stalls**: ticks that arrived more than two periods after their predecessor. Percentiles are the
  wrong tool for a 1 kHz loop — one 12 ms stall in 1000 ticks does not move p99, and it is the stall that
  damages the plant. (This is covered by `tests/test_rules.py::test_percentiles_and_verdict`.)
* **states**: `OK`, `LATE`, `OVERRUN`, `SAFESTOP` counted separately, so "the loop was slow" and "the
  loop stopped driving the actuator" are not averaged into one number.

`states` and `extra` are written by the application because only it knows whether a late tick was
survivable: `safety_loop.c` trips `SAFESTOP` after three consecutive late ticks and marks the trace with
the reason.

## Why static rules and a runtime probe in one tool

The probe tells you *that* the loop missed its deadline and by how much. It cannot tell you *why* — the
trace shows a 20 ms stall on tick 1 402, not the `fprintf` on line 212. The scanner reads the source and
names the mechanism. Keeping both in one binary means a CI job can do:

```bash
pulseguard scan src/ --sarif > pulseguard.sarif   # what the code does
build/safety_loop --trace trace.csv                # what it did on this run
pulseguard report trace.csv --profile host         # does it meet the deadline
```

and fail the build on either.

## Rule implementation notes

* Rules work on the tree-sitter C AST. `timer_settime(t, TIMER_ABSTIME, &its, NULL)` is matched by
  argument position, not by text, so a macro-wrapped or reformatted call is still read correctly.
* A rule never asserts "this is a bug". It states the mechanism and the field symptom, because the same
  construct is sometimes deliberate (a test driver that must hang, an overwrite timer used as a
  coalescing counter). Suppression is inline and carries a reason:
  `/* pulseguard: ignore PG001 -- reviewed: coalescing is the point here */`.
* Severity is about consequence, not confidence: `error` means a client can hang or the loop can miss a
  period with no other symptom; `warning` means the timing depends on load; `info` means a design choice
  that will surprise the next engineer.
