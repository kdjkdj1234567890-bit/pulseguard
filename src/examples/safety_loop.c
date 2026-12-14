/*
 * safety_loop.c - a 1 kHz servo supervisor written the way a QNX safety
 * application is written, with the classic hazards reachable from the command
 * line so that pulseguard can show them.
 *
 *   control thread : owns the deadline, runs the PID, trips safe-stop
 *   logger thread  : simulates io-blk work while holding a mutex
 *   hog thread     : simulates a chatty non-RT workload
 *
 * Everything here is portable: the QNX-specific part is behind pg_platform.h.
 */
#define _GNU_SOURCE
#include "pg_platform.h"
#include "pg_probe.h"

#include <errno.h>
#include <math.h>
#include <pthread.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

typedef struct {
    int64_t period_ns;
    int duration_ms;
    const char *trace_path;
    const char *label;
    int overwrite;
    int io_in_loop;
    int64_t logger_hold_ns;
    int prio_inherit;
    int hog;
    int64_t budget_ns;
    int safestop_factor;
} options;

static options opt = {
    .period_ns = 1000000,
    .duration_ms = 3000,
    .trace_path = NULL,
    .label = "default",
    .overwrite = 1,
    .io_in_loop = 0,
    .logger_hold_ns = 2000000,
    .prio_inherit = 0,
    .hog = 0,
    .budget_ns = 900000,
    .safestop_factor = 5,
};

static pthread_mutex_t log_mutex = PTHREAD_MUTEX_INITIALIZER;
static volatile int running = 1;
static volatile int log_flushes;

static int64_t now_ns(void) { return pg_mono_ns(); }

static void *logger_thread(void *arg)
{
    (void)arg;
    struct timespec nap = {0, 1000000};
    while (running) {
        pthread_mutex_lock(&log_mutex);
        /* The expensive part: a filesystem write that is a message to io-blk. */
        struct timespec hold = {opt.logger_hold_ns / 1000000000LL, opt.logger_hold_ns % 1000000000LL};
        nanosleep(&hold, NULL);
        log_flushes++;
        pthread_mutex_unlock(&log_mutex);
        nanosleep(&nap, NULL);
    }
    return NULL;
}

static void *hog_thread(void *arg)
{
    (void)arg;
    volatile double sink = 0.0;
    while (running) {
        int64_t until = now_ns() + 800000; /* 80 % duty */
        while (now_ns() < until)
            for (int i = 0; i < 2000; i++)
                sink += sin((double)i);
    }
    return NULL;
}

static void usage(const char *argv0)
{
    fprintf(stderr,
            "usage: %s [options]\n"
            "  --period-us N        control period (default 1000)\n"
            "  --duration-ms N      run time (default 3000)\n"
            "  --trace FILE         CSV trace path (default stdout)\n"
            "  --label S            scenario name in the trace header\n"
            "  --overwrite on|off   coalesce expired ticks (default on)\n"
            "  --io on|off          log with fprintf from inside the loop (default off)\n"
            "  --logger-hold-us N   how long the logger holds the mutex (default 2000)\n"
            "  --pi on|off          create the logger mutex with PTHREAD_PRIO_INHERIT (default off)\n"
            "  --hog on|off         run a 80%% CPU competitor (default off)\n"
            "  --budget-us N        per-tick execution budget (default 900)\n"
            "  --safestop-factor N  trip safe-stop after N consecutive late ticks (default 5)\n",
            argv0);
}

static int parse_onoff(const char *s)
{
    return (strcmp(s, "on") == 0 || strcmp(s, "1") == 0 || strcmp(s, "yes") == 0);
}

static int parse_args(int argc, char **argv)
{
    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        const char *v = (i + 1 < argc) ? argv[i + 1] : NULL;
        if (!strcmp(a, "--help") || !strcmp(a, "-h")) {
            usage(argv[0]);
            exit(0);
        } else if (!strcmp(a, "--period-us") && v) {
            opt.period_ns = atoll(v) * 1000;
            i++;
        } else if (!strcmp(a, "--duration-ms") && v) {
            opt.duration_ms = atoi(v);
            i++;
        } else if (!strcmp(a, "--trace") && v) {
            opt.trace_path = v;
            i++;
        } else if (!strcmp(a, "--label") && v) {
            opt.label = v;
            i++;
        } else if (!strcmp(a, "--overwrite") && v) {
            opt.overwrite = parse_onoff(v);
            i++;
        } else if (!strcmp(a, "--io") && v) {
            opt.io_in_loop = parse_onoff(v);
            i++;
        } else if (!strcmp(a, "--logger-hold-us") && v) {
            opt.logger_hold_ns = atoll(v) * 1000;
            i++;
        } else if (!strcmp(a, "--pi") && v) {
            opt.prio_inherit = parse_onoff(v);
            i++;
        } else if (!strcmp(a, "--hog") && v) {
            opt.hog = parse_onoff(v);
            i++;
        } else if (!strcmp(a, "--budget-us") && v) {
            opt.budget_ns = atoll(v) * 1000;
            i++;
        } else if (!strcmp(a, "--safestop-factor") && v) {
            opt.safestop_factor = atoi(v);
            i++;
        } else {
            fprintf(stderr, "unknown option: %s\n", a);
            usage(argv[0]);
            return -1;
        }
    }
    return 0;
}

/* ------------------------------------------------------------------ plant */

typedef struct {
    double position;
    double velocity;
    double setpoint;
    double integ;
} plant;

static double plant_step(plant *p, double command, double dt)
{
    /* Second order servo with damping: enough to make a PID meaningful. */
    double accel = 60.0 * command - 8.0 * p->velocity - 40.0 * (p->position - p->setpoint);
    p->velocity += accel * dt;
    p->position += p->velocity * dt;
    return p->position;
}

int main(int argc, char **argv)
{
    if (parse_args(argc, argv) != 0)
        return 2;

    if (pg_platform_init() != 0) {
        fprintf(stderr, "platform init failed\n");
        return 1;
    }

    int rt_ok = (pg_rt_self(60) == 0);
    if (!rt_ok) {
        fprintf(stderr,
                "note: SCHED_FIFO not granted (%s). Host runs are non-real-time;\n"
                "      pulseguard reports lateness as measured, not as guaranteed.\n",
                strerror(errno));
    }

    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    if (opt.prio_inherit) {
        /* QNX: without this, a prio 20 logger holding the mutex lets every
         * prio 21..59 thread run before the prio 60 control thread resumes. */
        pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT);
    }
    pthread_mutex_init(&log_mutex, &attr);
    pthread_mutexattr_destroy(&attr);

    pg_config cfg = {
        .trace_path = opt.trace_path,
        .period_ns = opt.period_ns,
        .flush_every = 200,
        .label = opt.label,
    };
    pg_probe *probe = pg_probe_open(&cfg);
    if (!probe) {
        fprintf(stderr, "cannot open trace\n");
        return 1;
    }

    pthread_t logger, hog;
    pthread_create(&logger, NULL, logger_thread, NULL);
    if (opt.hog)
        pthread_create(&hog, NULL, hog_thread, NULL);

    pg_tick *tick = pg_tick_open(opt.period_ns, 60, opt.overwrite ? PG_TICK_OVERWRITE : 0u);
    if (!tick) {
        fprintf(stderr, "cannot open tick source (%s)\n", strerror(errno));
        return 1;
    }

    plant p = {.position = 0.0, .velocity = 0.0, .setpoint = 1.0, .integ = 0.0};
    int64_t end_at = now_ns() + (int64_t)opt.duration_ms * 1000000;
    int consecutive_late = 0;
    int safestops = 0;
    uint64_t skipped_total = 0;

    while (running && now_ns() < end_at) {
        int64_t expected = 0;
        int overruns = 0;
        if (pg_tick_wait(tick, &expected, &overruns) != 0) {
            fprintf(stderr, "tick wait failed: %s\n", strerror(errno));
            break;
        }
        int64_t t0 = now_ns();
        int64_t late = t0 - expected;

        const char *state = "OK";
        char extra[64] = "";
        if (late > opt.budget_ns * (int64_t)opt.safestop_factor) {
            state = "SAFESTOP";
            safestops++;
            snprintf(extra, sizeof extra, "late=%lldus", (long long)(late / 1000));
        } else if (overruns > 0) {
            state = "OVERRUN";
            skipped_total += (uint64_t)overruns;
            snprintf(extra, sizeof extra, "coalesced=%d", overruns);
        } else if (late > opt.budget_ns) {
            state = "LATE";
            snprintf(extra, sizeof extra, "late=%lldus", (long long)(late / 1000));
        }

        if (strcmp(state, "OK") == 0) {
            consecutive_late = 0;
        } else if (++consecutive_late >= 3 && strcmp(state, "SAFESTOP") != 0) {
            /* Three late ticks in a row: hold the actuator, keep the loop alive. */
            state = "SAFESTOP";
            safestops++;
            snprintf(extra, sizeof extra, "consecutive=%d", consecutive_late);
        }

        if (strcmp(state, "SAFESTOP") == 0) {
            pg_platform_mark(0x51, (unsigned long)safestops);
        } else {
            double dt = (double)opt.period_ns / 1e9;
            double error = p.setpoint - p.position;
            p.integ += error * dt;
            if (p.integ > 2.0)
                p.integ = 2.0;
            if (p.integ < -2.0)
                p.integ = -2.0;
            double command = 1.2 * error + 2.0 * p.integ + 0.02 * p.velocity;
            plant_step(&p, command, dt);
        }

        if (opt.io_in_loop) {
            /* The hazard PG011 catches: stdio inside the deadline band. */
            fprintf(stderr, "tick %lld pos=%.3f\n", (long long)t0, p.position);
        }
        if ((expected / opt.period_ns) % 10 == 0) {
            pthread_mutex_lock(&log_mutex);
            pthread_mutex_unlock(&log_mutex);
        }

        int64_t t1 = now_ns();
        if (t1 - t0 > opt.budget_ns && strcmp(state, "OK") == 0) {
            state = "LATE";
            snprintf(extra, sizeof extra, "exec=%lldus", (long long)((t1 - t0) / 1000));
        }
        pg_probe_record(probe, expected, t0, t1 - t0, state, extra);
    }

    running = 0;
    pg_tick_close(tick);
    pthread_join(logger, NULL);
    if (opt.hog)
        pthread_join(hog, NULL);

    uint64_t ticks = 0, misses = 0;
    int64_t max_late = 0;
    pg_probe_stats(probe, &ticks, &misses, &max_late);
    int rc = pg_probe_error(probe);
    pg_probe_close(probe);

    fprintf(stderr,
            "summary label=%s ticks=%llu late_or_miss=%llu max_late_us=%lld safestops=%d coalesced=%llu rt=%s pi=%s io=%s overwrite=%s\n",
            opt.label, (unsigned long long)ticks, (unsigned long long)misses,
            (long long)(max_late / 1000), safestops, (unsigned long long)skipped_total,
            rt_ok ? "granted" : "eprem", opt.prio_inherit ? "on" : "off", opt.io_in_loop ? "on" : "off",
            opt.overwrite ? "on" : "off");
    return rc == 0 ? 0 : 1;
}
