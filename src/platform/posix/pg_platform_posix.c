/*
 * pg_platform_posix.c - host implementation used by CI and by the demo.
 *
 * It is deliberately honest about what it is: there is no microkernel here, so
 * the tick is an absolute clock_nanosleep() and real-time priority usually
 * fails with EPERM on a hosted runner. The semantics the rules care about are
 * preserved:
 *   - deadlines are absolute, so lateness does not accumulate;
 *   - PG_TICK_OVERWRITE really does drop expired ticks instead of queueing
 *     them, which is what makes the same source fail the same way as on QNX.
 */
#define _GNU_SOURCE
#include "pg_platform.h"

#include <errno.h>
#include <pthread.h>
#include <sched.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

struct pg_tick {
    int64_t period_ns;
    int64_t next_ns;
    int overwrite;
    int prio;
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
    /* Fails with EPERM without CAP_SYS_NICE. Callers report it; they do not
     * treat it as fatal. */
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
    return pg_mono_ns();
}

pg_tick *pg_tick_open(int64_t period_ns, int priority, unsigned flags)
{
    pg_tick *t = (pg_tick *)calloc(1, sizeof *t);
    if (!t)
        return NULL;
    t->period_ns = period_ns;
    t->overwrite = (flags & PG_TICK_OVERWRITE) != 0;
    t->prio = priority;
    t->next_ns = pg_mono_ns() + period_ns;
    return t;
}

static void sleep_until(int64_t deadline_ns)
{
    struct timespec ts;
    ts.tv_sec = (time_t)(deadline_ns / 1000000000LL);
    ts.tv_nsec = (long)(deadline_ns % 1000000000LL);
    while (clock_nanosleep(CLOCK_MONOTONIC, TIMER_ABSTIME, &ts, NULL) == EINTR)
        ;
}

int pg_tick_wait(pg_tick *t, int64_t *expected_ns, int *overruns)
{
    if (!t) {
        errno = EINVAL;
        return -1;
    }
    sleep_until(t->next_ns);
    int64_t now = pg_mono_ns();
    int64_t deadline = t->next_ns;

    if (expected_ns)
        *expected_ns = deadline;

    /* Count how many whole periods the consumer has already missed by the time
     * it comes back to wait again. */
    int skipped = 0;
    while (deadline + t->period_ns <= now) {
        deadline += t->period_ns;
        skipped++;
    }
    if (overruns)
        *overruns = skipped;

    if (t->overwrite) {
        /* Coalesced: jump straight to the newest period, the missed ones are lost. */
        t->next_ns = deadline + t->period_ns;
    } else {
        /* Queued: the loop is late by one period and must catch up, which is a
         * different failure (a burst of back-to-back ticks). */
        t->next_ns = t->next_ns + t->period_ns;
        if (t->next_ns < now)
            t->next_ns = now + t->period_ns / 10;
    }
    return 0;
}

void pg_tick_close(pg_tick *t)
{
    free(t);
}

void pg_platform_mark(unsigned code, unsigned long data)
{
    (void)code;
    (void)data;
}
