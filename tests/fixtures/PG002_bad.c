#include <unistd.h>
#include <time.h>

extern struct itimerspec its;
extern timer_t timer;

void pace(void)
{
    for (;;) {
        do_work();
        usleep(1000);
    }
}

void start(void)
{
    timer_settime(timer, 0, &its, NULL);
}
