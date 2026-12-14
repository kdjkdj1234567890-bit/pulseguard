#include <sys/siginfo.h>

void arm_all(int coid, timer_t a, timer_t b)
{
    struct sigevent one, two;
    SIGEV_PULSE_INIT(&one, coid, 60, 7, 0x11);
    SIGEV_PULSE_INIT(&two, coid, 63, 7, 0x11);
    timer_create(CLOCK_MONOTONIC, &one, &a);
    timer_create(CLOCK_MONOTONIC, &two, &b);
}
