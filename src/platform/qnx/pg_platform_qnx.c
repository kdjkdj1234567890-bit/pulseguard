/*
 * pg_platform_qnx.c - QNX 8.0 implementation: a channel, a pulse and an
 * absolute CLOCK_MONOTONIC timer. This is the file that only exists because
 * the target is QNX; everything above it is portable.
 *
 * Build:  qcc -Vgcc_ntox86_64 -O2 -Isrc/include -c pg_platform_qnx.c
 */
#include "pg_platform.h"

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdio.h>
#include <string.h>
#include <sys/neutrino.h>
#include <sys/syspage.h>
#include <sys/trace.h>
#include <time.h>

#define PG_PULSE_TICK (_PULSE_CODE_MINAVAIL + 7)

struct pg_tick {
    int chid;
    int coid;
    timer_t timer;
    struct sigevent sev;
    struct itimerspec its;
    int64_t period_ns;
    int64_t next_ns;      /* absolute deadline of the tick we are waiting for */
    int64_t last_expected;
    int overwrite;
};

int pg_platform_init(void)
{
    return 0;
}

int pg_rt_self(int priority)
{
    struct sched_param sp;
    memset(&sp, 0, sizeof sp);
    sp.sched_priority = priority;
    /* SCHED_FIFO, not SCHED_RR: a control loop must not be time-sliced
     * against another thread of the same priority. */
    return pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
}

int64_t pg_mono_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (int64_t)ts.tv_sec * 1000000000LL + ts.tv_nsec;
}

int64_t pg_cpu_cycles(void)
{
    return (int64_t)ClockCycles();
}

pg_tick *pg_tick_open(int64_t period_ns, int priority, unsigned flags)
{
    static pg_tick storage;
    pg_tick *t = &storage;

    memset(t, 0, sizeof *t);
    t->period_ns = period_ns;
    t->overwrite = (flags & PG_TICK_OVERWRITE) != 0;

    /* _NTO_CHF_FIXED_PRIORITY: pulses are delivered at the priority encoded in
     * the sigevent, instead of being queued behind the receiver's work. */
    t->chid = ChannelCreate(_NTO_CHF_FIXED_PRIORITY);
    if (t->chid < 0)
        return NULL;

    t->coid = ConnectAttach(0, 0, t->chid, _NTO_SIDE_CHANNEL, 0);
    if (t->coid < 0) {
        ChannelDestroy(t->chid);
        return NULL;
    }

    SIGEV_PULSE_INIT(&t->sev, t->coid, priority, PG_PULSE_TICK, 0);
    if (t->overwrite)
        t->sev.sigev_notify_attributes = (void *)SIGEV_FLAG_OVERWRITE; /* pulseguard: ignore PG001 -- opt-in demo of tick coalescing */

    if (timer_create(CLOCK_MONOTONIC, &t->sev, &t->timer) != 0) {
        ConnectDetach(t->coid);
        ChannelDestroy(t->chid);
        return NULL;
    }

    t->next_ns = pg_mono_ns() + period_ns;
    t->its.it_value.tv_sec = (time_t)(t->next_ns / 1000000000LL);
    t->its.it_value.tv_nsec = (long)(t->next_ns % 1000000000LL);
    t->its.it_interval.tv_sec = 0;
    t->its.it_interval.tv_nsec = 0;
    if (timer_settime(t->timer, TIMER_ABSTIME, &t->its, NULL) != 0) {
        timer_delete(t->timer);
        ConnectDetach(t->coid);
        ChannelDestroy(t->chid);
        return NULL;
    }
    return t;
}

int pg_tick_wait(pg_tick *t, int64_t *expected_ns, int *overruns)
{
    struct _pulse pulse;
    int rcvid;

    do {
        rcvid = MsgReceivePulse(t->chid, &pulse, sizeof pulse, NULL);
    } while (rcvid < 0 && errno == EINTR);

    if (rcvid < 0)
        return -1;

    if (expected_ns)
        *expected_ns = t->next_ns;

    /* timer_getoverrun() is the kernel's own count of expiries that were
     * coalesced into the pulse we just consumed. With SIGEV_FLAG_OVERWRITE it
     * reports the ticks that were silently dropped; without it, it reports the
     * backlog the loop has to catch up on. */
    if (overruns)
        *overruns = (int)timer_getoverrun(t->timer);

    t->last_expected = t->next_ns;
    t->next_ns += t->period_ns;

    t->its.it_value.tv_sec = (time_t)(t->next_ns / 1000000000LL);
    t->its.it_value.tv_nsec = (long)(t->next_ns % 1000000000LL);
    timer_settime(t->timer, TIMER_ABSTIME, &t->its, NULL);
    return 0;
}

void pg_tick_close(pg_tick *t)
{
    if (!t)
        return;
    timer_delete(t->timer);
    ConnectDetach(t->coid);
    ChannelDestroy(t->chid);
}

void pg_platform_mark(unsigned code, unsigned long data)
{
    /* Visible in `tracelogger` / QNX Momentics System Profiler. */
    TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, code, data);
}
