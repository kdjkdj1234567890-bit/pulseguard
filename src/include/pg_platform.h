/*
 * pg_platform.h - the only part of pulseguard that knows which OS it is on.
 *
 * Two implementations exist with this exact header:
 *   src/platform/qnx/pg_platform_qnx.c      QNX 8.0 (channel + pulse + timer)
 *   src/platform/posix/pg_platform_posix.c  Linux/macOS (absolute clock_nanosleep)
 *
 * The application (src/examples/*.c) and the probe (src/core/pg_probe.c) are
 * written once and compile unchanged for both. That is what lets a QNX control
 * loop be exercised in host CI at all.
 */
#ifndef PG_PLATFORM_H
#define PG_PLATFORM_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Tick delivery may coalesce: if the consumer is still busy when the next period
 * expires, the expired tick is dropped instead of queued. On QNX this is
 * SIGEV_FLAG_OVERWRITE; the POSIX layer models the same semantics so the
 * host run and the target run fail the same way. */
#define PG_TICK_OVERWRITE 0x1u

typedef struct pg_tick pg_tick;

/* Prepare the process for real-time use. Returns 0 on success. */
int pg_platform_init(void);

/* Put the calling thread into the real-time scheduling band.
 * QNX: SCHED_FIFO at `priority`. POSIX: SCHED_FIFO, which needs CAP_SYS_NICE;
 * a host CI runner normally gets EPERM here, and pulseguard reports that state
 * instead of pretending the run was real-time. */
int pg_rt_self(int priority);

/* Monotonic nanoseconds. Never CLOCK_REALTIME: see rule PG003. */
int64_t pg_mono_ns(void);

/* QNX: ClockCycles() - a free running CPU cycle counter, cheap enough for the
 * inside of a 1 kHz loop. POSIX: falls back to pg_mono_ns(). */
int64_t pg_cpu_cycles(void);

/* Open a periodic tick source with an absolute, drift-free deadline.
 * `priority` is the priority the tick raises the receiver to (QNX pulse
 * priority). `flags` accepts PG_TICK_OVERWRITE. */
pg_tick *pg_tick_open(int64_t period_ns, int priority, unsigned flags);

/* Block until the next tick. On success fills the deadline this tick was
 * scheduled for and the number of periods that elapsed unnoticed (QNX:
 * timer_getoverrun()). Returns 0, or -1 with errno set. */
int pg_tick_wait(pg_tick *tick, int64_t *expected_ns, int *overruns);

void pg_tick_close(pg_tick *tick);

/* Mark an event for the QNX system profiler / tracelogger trace.
 * QNX: TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, ...). POSIX: no-op. */
void pg_platform_mark(unsigned code, unsigned long data);

#ifdef __cplusplus
}
#endif

#endif /* PG_PLATFORM_H */
