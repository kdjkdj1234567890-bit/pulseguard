# Validation

Two questions matter for a rule set: *does it fire when it should* (recall) and *does it stay quiet when
it should not* (precision). The fixtures answer the first, a real QNX BSP answers the second.

## 1. Fixtures — 13/13 recall, 0 false positives

`tests/fixtures/` holds one failing and one passing file per rule (`PGxxx_bad.c`, `PGxxx_good.c`). The
passing file is the interesting one: it is written to be *the minimal correct version of the same code*,
so a rule that fires on it has misread the mechanism.

```
$ python -m pulseguard selftest
Ran 27 tests in 0.08s
OK
```

27 = 13 firing tests + 13 quiet tests + 1 trace-analysis test.

## 2. A real QNX 8 BSP — 680 files, 13 findings

Corpus: [`varghes/Raspberry-QNX`](https://github.com/varghes/Raspberry-QNX), a public Raspberry Pi QNX
BSP (679 `.c`/`.h` files under `Bsp_Rasp/src`, drivers, resource managers, Photon code).

```
$ pulseguard scan Raspberry-QNX
680 files scanned | 2 errors | 11 warnings | 0 info
```

| rule | hits | where | reading |
|---|---|---|---|
| PG002 | 7 | `devb/mmcsd` (`delay(1)`, `nanosleep`), `devi/lib/photon.c` (`delay(500)`), `devi/at91sam9xx/touch.c` (`delay(dp->intr_delay)`) | relative sleeps in card-init, debounce and Photon loops — the period includes the work time, so the timings are load-dependent |
| PG003 | 3 | `devb/mmcsd/sim.c`, `sim_sta2x11.c`, `devi/lib/lib.c` (`timer_create(CLOCK_REALTIME, ...)`) | watchdog/simulation timers on the wall clock: an NTP step moves the deadline |
| PG004 | 2 | `devb/mmcsd/sim.c`, `sim_mmc.c` (`MsgReceivev` loop) | simulator paths that deliberately never answer; the message says "no reply path found in this function", not "bug" |
| PG007 | 1 | `devi/at91sam9xx/touch.c` (`pthread_mutex_init(&dp->mutex, NULL)`, same file raises a `SCHED_FIFO` thread) | the inverted-mutex pattern in an interrupt-driven driver |

11 of 13 are hazards by the rule's own definition; 2 are a test driver whose job is to hang. No finding
in the 680 files was produced by a construct outside the rule's description.

## 3. What validation changed

Three rules were wrong before this corpus was run, and the fixes are the reason the finding count is 13
rather than 21:

| rule | first behaviour | fix |
|---|---|---|
| PG003 | fired on **every** `clock_gettime(CLOCK_REALTIME, &t)` | now only on timer/deadline *sources* (`timer_create`, `TimerTimeout`, `clock_nanosleep`); timestamping with the wall clock is correct and stays quiet |
| PG004 | fired on `MsgReceivePulse()` loops | a pulse has no sender waiting for a reply; only `MsgReceive`/`MsgReceivev` are checked |
| PG005 | compared pulse codes by *text*, so two call sites sharing the variable name `code` looked identical | only literal `(code, value)` pairs are compared |

That is also why the repository scans its own QNX layer clean:

```
$ pulseguard scan src/
6 files scanned | 0 errors | 0 warnings | 0 info
```

## 4. Probe on measured traces

`demo/baseline.csv` and `demo/fixed.csv` are real traces from `build/safety_loop` on the machine that
built this submission (4 vCPU, no `CAP_SYS_NICE`). They are kept in the repository because a report tool
with hand-written example numbers proves nothing.

| metric | baseline (hazards on) | fixed |
|---|---|---|
| ticks in 3 s | 1066 | 3000 |
| p50 lateness | 64.9 µs | 67.9 µs |
| p99 lateness | 18 344.6 µs | 104.7 µs |
| WCET | 20 061.5 µs | 577.8 µs |
| stalls (> 2 periods) | 141 | 0 |
| safe-stops | 141 | 0 |
| verdict (`--profile host`) | FAIL (miss ratio 13.23 %) | PASS |

The baseline loses two thirds of its periods: that is `PG001` (coalescing) plus `PG011` (a `fprintf` per
tick) plus a 20 ms mutex hold, which is what the trace looks like when the three mechanisms combine.
The fixed run keeps the same host noise floor as every other process on the box and passes.
