#include <time.h>

extern timer_t tick_timer;
extern struct itimerspec its;
extern int64_t next_deadline_ns;

void tick_handler(int chid)
{
    struct _pulse pulse;
    for (;;) {
        MsgReceivePulse(chid, &pulse, sizeof pulse, NULL);
        control_step();
        next_deadline_ns += 1000000;
        its.it_value.tv_sec = next_deadline_ns / 1000000000LL;
        its.it_value.tv_nsec = next_deadline_ns % 1000000000LL;
        timer_settime(tick_timer, TIMER_ABSTIME, &its, NULL);
    }
}
