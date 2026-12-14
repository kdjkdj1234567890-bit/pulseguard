#include <signal.h>
#include <time.h>

void on_tick(union sigval v);

void arm(timer_t timer)
{
    struct sigevent sev;
    SIGEV_THREAD_INIT(&sev, on_tick, NULL, NULL);
    timer_create(CLOCK_MONOTONIC, &sev, &timer);
}
