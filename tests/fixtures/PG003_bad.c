#include <time.h>

void arm(timer_t timer)
{
    struct sigevent sev;
    struct itimerspec its = {{0}};
    SIGEV_PULSE_INIT(&sev, 0, 60, 1, 0);
    if (timer_create(CLOCK_REALTIME, &sev, &timer) == -1)
        return;
    timer_settime(timer, TIMER_ABSTIME, &its, NULL);
}
