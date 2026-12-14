#include <time.h>

extern struct itimerspec its;
extern timer_t timer;

void pace(void)
{
    for (;;) {
        wait_for_tick();
        do_work();
    }
}

void start(void)
{
    timer_settime(timer, TIMER_ABSTIME, &its, NULL);
}
