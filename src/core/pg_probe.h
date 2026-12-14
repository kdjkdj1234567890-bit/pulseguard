/*
 * pg_probe.h - the record side of pulseguard, linked into the QNX application.
 *
 * A control loop calls pg_probe_record() once per period. The CSV it writes is
 * what `pulseguard report` turns into percentiles and a PASS/FAIL verdict.
 * Overhead is one clock read and one buffered fwrite per tick, so the probe can
 * stay in a shipped image behind a runtime flag.
 */
#ifndef PG_PROBE_H
#define PG_PROBE_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct {
    const char *trace_path;  /* NULL = stdout */
    int64_t period_ns;       /* nominal period, written to the header */
    int flush_every;         /* flush every N ticks, 0 = only at close */
    const char *label;       /* scenario name, written to the header */
} pg_config;

typedef struct pg_probe pg_probe;

pg_probe *pg_probe_open(const pg_config *cfg);

/* state: "OK", "LATE", "MISS", "OVERRUN", "SAFESTOP". extra: free text, may be NULL. */
void pg_probe_record(pg_probe *p, int64_t expected_ns, int64_t actual_ns, int64_t exec_ns,
                     const char *state, const char *extra);

void pg_probe_stats(pg_probe *p, uint64_t *ticks, uint64_t *misses, int64_t *max_late_ns);

/* 0 when the probe is healthy; -1 when the trace file could not be written. */
int pg_probe_error(pg_probe *p);

void pg_probe_close(pg_probe *p);

#ifdef __cplusplus
}
#endif

#endif /* PG_PROBE_H */
