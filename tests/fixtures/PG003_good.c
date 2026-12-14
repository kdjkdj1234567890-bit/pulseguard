#include <time.h>

struct timespec stamp_now(void)
{
    struct timespec ts;
    /* A timestamp for a log line: correct use of the wall clock. */
    clock_gettime(CLOCK_REALTIME, &ts);
    return ts;
}

void arm(timer_t timer)
{
    struct sigevent sev;
    SIGEV_PULSE_INIT(&sev, 0, 60, 1, 0);
    timer_create(CLOCK_MONOTONIC, &sev, &timer);
}
