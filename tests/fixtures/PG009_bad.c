#include <time.h>

extern timer_t tick_timer;
extern struct itimerspec its;

void tick_handler(int chid)
{
    struct _pulse pulse;
    for (;;) {
        MsgReceivePulse(chid, &pulse, sizeof pulse, NULL);
        control_step();
        timer_settime(tick_timer, 0, &its, NULL);
    }
}
