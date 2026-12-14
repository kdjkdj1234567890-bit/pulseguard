#include <signal.h>
#include <time.h>

void arm(int coid, timer_t timer)
{
    struct sigevent sev;
    SIGEV_PULSE_INIT(&sev, coid, 60, 1, 0);
    timer_create(CLOCK_MONOTONIC, &sev, &timer);
}
