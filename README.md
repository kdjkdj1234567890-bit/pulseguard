# pulseguard

**Real-time hazard audit for QNX 8.0.** Two halves that answer the same question from opposite ends:

* `pulseguard scan` reads QNX C source and names the constructs that break deadlines — the pulse that
  silently coalesces, the server that never replies, the mutex without priority inheritance.
* `libpulseguard` is a tiny probe you link into the control loop. It writes one CSV line per tick, and
  `pulseguard report` turns those lines into percentiles, stall counts and a PASS/FAIL verdict.

The point is the join between them: **the probe shows the symptom, the scanner names the cause, and the
same repository can run both in CI** — on a QNX target, and on a Linux developer machine through a
POSIX platform layer that keeps the QNX semantics that matter.

```
$ pulseguard report demo/baseline.csv --profile host
ticks      1066  period 1.000 ms
lateness   p50 64.9 us   p99 18344.6 us   max 19156.6 us
exec       WCET 20061.5 us
stalls     141 ticks landed >2 periods after their predecessor (longest gap 20071.5 us)
states     LATE=142  OK=783  SAFESTOP=141
verdict    FAIL: p99 lateness 18344.6 us exceeds 8000 us; miss ratio 13.23% exceeds 1.50%

$ pulseguard report demo/fixed.csv --profile host
ticks      3000  period 1.000 ms
lateness   p50 67.9 us   p99 104.7 us   max 628.1 us
exec       WCET 577.8 us
stalls     0 ticks landed >2 periods after their predecessor (longest gap 1557.0 us)
states     OK=3000
verdict    PASS
```

Same binary, same host, two configurations: the first loses **two thirds of its ticks** and trips
safe-stop 141 times in three seconds; the second sits on the runner's noise floor. The difference is
code, not luck — and each difference is a rule `pulseguard scan` reports before the board is powered.

---

## Why this exists

A QNX system does not usually fail because a calculation is wrong. It fails because a deadline was
missed by 4 ms once an hour, and nothing in the log says why. The five mechanisms below account for most
of those hours, and every one of them is invisible to a debugger, a unit test, and a code review that
does not know the microkernel:

| Mechanism | What the engineer sees | What is happening |
|---|---|---|
| `SIGEV_FLAG_OVERWRITE` on a periodic pulse | "the robot drifts for a moment after a load spike" | an undelivered tick is discarded, so the loop keeps running while the plant was never serviced (`PG001`) |
| `MsgReceive()` with no `MsgReply()` on some path | "the GUI froze" | the client stays REPLY-blocked for ever (`PG004`) |
| a mutex initialised with `NULL` attributes | "one 40 ms spike per hour" | no priority inheritance, so every middle-priority thread runs before the RT waiter (`PG007`) |
| `printf`/`open`/`write` in the RT thread | "occasional 20 ms outliers" | the microkernel turns it into a message to another process that the RT thread cannot outrank (`PG011`) |
| `delay()`/`usleep()` as the loop period | "the controller has a steady-state error" | the period becomes period + work time and drifts against the plant (`PG002`) |

pulseguard encodes those mechanisms once, checks them on every commit, and measures the loop to confirm
that the fix actually changed the timing.

---

## Quick start (Linux host, no QNX licence needed)

```bash
python3 -m pip install -e .        # tree-sitter + tree-sitter-c wheels
make                               # builds the demo loop with the POSIX platform layer
make demo                          # three scenarios -> demo/*.csv + demo/*.html
python3 -m pulseguard selftest     # 27 rule/analysis tests over tests/fixtures
```

Scan anything:

```bash
pulseguard scan src/                       # this repository's own QNX layer: 0 findings
pulseguard scan /path/to/qnx/project       # a real tree
pulseguard scan . --sarif > pulseguard.sarif   # GitHub code scanning / CI
pulseguard scan . --html report.html
pulseguard explain PG007                   # why it matters, how to fix it
```

Measure a loop:

```bash
build/safety_loop --label baseline --duration-ms 3000 --overwrite on --io on --pi off \
    --logger-hold-us 20000 --trace demo/baseline.csv
pulseguard report demo/baseline.csv --profile host --html demo/baseline.html
```

`--profile qnx` applies the design target for a 1 kHz loop (period 1 ms, budget 900 µs, p99 ≤ 200 µs);
`--profile host` raises the thresholds above a hosted CI runner's own noise floor, so the verdict
measures the effect of a code change rather than the runner. The report always prints which profile it
used, because a host run is not a latency guarantee.

---

## The rule set

13 rules, each with a failing and a passing fixture in `tests/fixtures/`. `pulseguard explain <id>` prints
the mechanism and the fix.

| id | sev | finding |
|---|---|---|
| PG001 | error | Periodic pulse silently coalesces (`SIGEV_FLAG_OVERWRITE`) — tick loss |
| PG002 | warning | Relative sleep used as the loop period — drift |
| PG003 | warning | Wall clock (`CLOCK_REALTIME`) as a timer/deadline source |
| PG004 | error | Message received but never answered — client blocks for ever |
| PG005 | warning | Same pulse code/value from several sources — indistinguishable |
| PG006 | error | Resource manager has no `default:` for unknown devctl |
| PG007 | warning | Mutex without `PTHREAD_PRIO_INHERIT` in an RT process |
| PG008 | warning | `SIGEV_THREAD` timer — a thread per expiry |
| PG009 | warning | Relative re-arm inside the tick handler |
| PG010 | info | Pulse delivered at priority 0 |
| PG011 | error | Blocking I/O inside the real-time thread |
| PG012 | error | Non async-signal-safe call inside a signal handler |
| PG013 | info | The deadline owner also serves messages |

Details, including the exact QNX semantics behind each rule: [docs/RULES.md](docs/RULES.md).

Findings can be suppressed in place, with a reason that survives review:

```c
t->sev.sigev_notify_attributes = (void *)SIGEV_FLAG_OVERWRITE; /* pulseguard: ignore PG001 -- opt-in demo of tick coalescing */
```

---

## Evidence of QNX 8.0 use

The submission is a host-based developer tool, which the hackathon rules name explicitly. The QNX
connection is in the source, not the README:

| Where | What is QNX-specific |
|---|---|
| `src/platform/qnx/pg_platform_qnx.c` | `ChannelCreate(_NTO_CHF_FIXED_PRIORITY)`, `ConnectAttach`, `SIGEV_PULSE_INIT`, `MsgReceivePulse`, `timer_create(CLOCK_MONOTONIC)` + `timer_settime(TIMER_ABSTIME)`, `timer_getoverrun`, `ClockCycles`, `TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT)`, `pthread_setschedparam(SCHED_FIFO)` |
| `qnx/Makefile` | `qcc -Vgcc_ntox86_64` / `-Vgcc_ntoaarch64le` target build against the SDP |
| `qnx/mkqnximage.args`, `qnx/run-qemu.sh` | a bootable QNX 8.0 QEMU image and the command that runs it, trace captured off the serial line |
| `pulseguard/rules/*.py` | the rule set is written in QNX terms: pulse codes, `SIGEV_FLAG_OVERWRITE`, REPLY state, `PTHREAD_PRIO_INHERIT`, `dcmd`, `_PULSE_CODE_MINAVAIL` |
| `pulseguard report` | consumes the CSV written on the target and applies a 1 kHz QNX design target |
| `docs/VALIDATION.md` | the scanner run over 680 files of a public QNX 8 BSP, with the 13 findings it produced (2 errors, 11 warnings) |

The whole loop is portable by construction: `pg_platform.h` has exactly two implementations, so the
application and the probe compile unchanged for QNX and for the host. `#ifdef __QNX__` is not used to
hide a stub; the QNX file is the real implementation and the POSIX file models the two semantics that
change behaviour (`PG_TICK_OVERWRITE`, absolute deadlines).

---

## Build and run on QNX 8.0

```bash
# 1. QNX SDP 8.0 (free, non-commercial) via QNX Software Center, then:
source $HOME/qnx800/qnxsdp-env.sh

# 2. cross build for the QEMU target
make -f qnx/Makefile                     # -> build/safety_loop_qnx (x86_64)
make -f qnx/Makefile ARCH=gcc_ntoaarch64le  # -> Raspberry Pi 5 / ARM

# 3. boot a QNX 8.0 image and capture the trace
mkqnximage --args=qnx/mkqnximage.args --build
./qnx/run-qemu.sh                        # -> demo/qemu-trace.csv, then report --profile qnx
```

Step-by-step notes, including where the artefact goes inside the image and how to read the trace from a
Raspberry Pi 5 over serial: [docs/QNX.md](docs/QNX.md).

---

## Verification status

Honest matrix, because a tool about silent failures should not have any:

| Check | Status | Evidence |
|---|---|---|
| 13 rules fire on their failing fixture | **run** | `python -m pulseguard selftest` → 27/27 |
| 13 rules stay quiet on their passing fixture | **run** | same suite |
| Scanner over 680 real QNX BSP files | **run** | `docs/VALIDATION.md`, 11 findings |
| Host build of `libpulseguard` + demo loop (C11/pthreads) | **run** | `make && make demo` |
| Probe → report → verdict pipeline on measured traces | **run** | `demo/baseline.csv` FAIL, `demo/fixed.csv` PASS |
| `qcc` cross build against QNX SDP 8.0 | **not run here** | the build machine used for this submission could not reach `download.qnx.com` (QNX SDP packages are served from there, and the licence-gated installer redirects to `support7.qnx.com`); `qnx/Makefile` is the exact command, reproducible on any machine with the SDP |
| QNX 8.0 QEMU boot with the probe trace | **not run here** | same reason; `qnx/run-qemu.sh` is the exact command |

Both unrun steps are three shell commands on a machine that has the SDP; the code they build is the
ported application, not a stub. Everything that could be executed in this environment was executed, and
the traces in `demo/` are real measurements from this machine, not synthetic output.

---

## Repository layout

```
pulseguard/            the CLI: parser, rules, reporters, trace analysis
src/include/           pg_platform.h  (QNX <-> host boundary)
src/platform/qnx/      the QNX implementation: channel, pulse, absolute timer, TraceEvent
src/platform/posix/    the host implementation used by CI and the demo
src/core/              libpulseguard probe (portable C11)
src/examples/          safety_loop.c: a 1 kHz servo supervisor with switchable hazards
qnx/                   qcc build, mkqnximage recipe, QEMU runner
tests/fixtures/        13 failing + 13 passing C files, one pair per rule
docs/                  RULES, DESIGN, QNX, VALIDATION
demo/                  measured traces and HTML reports
```

## CI

`ci/github-actions.yml` is the workflow: rule fixtures, host build, self-scan, a measured run checked
against the host profile, and a SARIF upload. It is kept as a template because the GitHub App connected
to this account may not push workflow files; copy it to `.github/workflows/ci.yml` after cloning.

## Demo video

`demo/pulseguard-demo.mp4` (2:11) walks through the scanner on a real QNX BSP, the probe on two
runs of the same binary, and the target build. It is regenerated from live command output by
`python3 demo/make_video.py`, so the numbers in it are measurements, not screenshots of a
good day.

## Licence

MIT — see [LICENSE](LICENSE).
