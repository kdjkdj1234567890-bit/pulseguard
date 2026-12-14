#include <time.h>
#include <sys/siginfo.h>

extern struct itimerspec its;

void arm_tick(int coid, timer_t timer)
{
    struct sigevent sev;
    SIGEV_PULSE_INIT(&sev, coid, 60, 1, 0);
    timer_settime(timer, TIMER_ABSTIME, &its, NULL);
}
