#include <pthread.h>
#include <sched.h>

void *control(void *arg)
{
    struct sched_param sp = {.sched_priority = 60};
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    for (;;) {
        step();
        log_ring_push(sample());
    }
}
