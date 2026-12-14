/*
 * pg_probe.c - writes the tick trace that `pulseguard report` analyses.
 * Portable C11: same object file links on QNX 8.0 and on the Linux host.
 */
#include "pg_probe.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

struct pg_probe {
    FILE *out;
    int owns_file;
    int flush_every;
    uint64_t ticks;
    uint64_t misses;
    int64_t max_late_ns;
    int error;
};

pg_probe *pg_probe_open(const pg_config *cfg)
{
    pg_probe *p = (pg_probe *)calloc(1, sizeof *p);
    if (!p)
        return NULL;

    if (cfg && cfg->trace_path) {
        p->out = fopen(cfg->trace_path, "w");
        p->owns_file = 1;
    } else {
        p->out = stdout;
    }
    if (!p->out) {
        free(p);
        return NULL;
    }
    p->flush_every = cfg ? cfg->flush_every : 0;

    fprintf(p->out, "# pulseguard probe v1\n");
    fprintf(p->out, "# label=%s\n", (cfg && cfg->label) ? cfg->label : "default");
    fprintf(p->out, "# period_ns=%lld\n", (long long)(cfg ? cfg->period_ns : 0));
    fprintf(p->out, "seq,expected_ns,actual_ns,exec_ns,state,extra\n");
    return p;
}

void pg_probe_record(pg_probe *p, int64_t expected_ns, int64_t actual_ns, int64_t exec_ns,
                     const char *state, const char *extra)
{
    if (!p || !p->out) {
        return;
    }
    int64_t late = actual_ns - expected_ns;
    if (late > p->max_late_ns)
        p->max_late_ns = late;
    if (state && strcmp(state, "OK") != 0)
        p->misses++;
    p->ticks++;

    fprintf(p->out, "%llu,%lld,%lld,%lld,%s,%s\n",
            (unsigned long long)p->ticks,
            (long long)expected_ns,
            (long long)actual_ns,
            (long long)exec_ns,
            state ? state : "OK",
            extra ? extra : "");

    if (p->flush_every > 0 && (p->ticks % (uint64_t)p->flush_every) == 0)
        fflush(p->out);
}

void pg_probe_stats(pg_probe *p, uint64_t *ticks, uint64_t *misses, int64_t *max_late_ns)
{
    if (!p)
        return;
    if (ticks)
        *ticks = p->ticks;
    if (misses)
        *misses = p->misses;
    if (max_late_ns)
        *max_late_ns = p->max_late_ns;
}

int pg_probe_error(pg_probe *p)
{
    return p ? p->error : -1;
}

void pg_probe_close(pg_probe *p)
{
    if (!p)
        return;
    if (p->out) {
        fflush(p->out);
        if (p->owns_file)
            fclose(p->out);
    }
    free(p);
}
