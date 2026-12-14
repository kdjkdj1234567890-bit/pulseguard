#include <pthread.h>
#include <sched.h>

static pthread_mutex_t log_lock;

void *control(void *arg)
{
    struct sched_param sp = {.sched_priority = 60};
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    pthread_mutex_lock(&log_lock);
    pthread_mutex_unlock(&log_lock);
    return NULL;
}

void init(void)
{
    pthread_mutexattr_t attr;
    pthread_mutexattr_init(&attr);
    pthread_mutexattr_setprotocol(&attr, PTHREAD_PRIO_INHERIT);
    pthread_mutex_init(&log_lock, &attr);
    pthread_mutexattr_destroy(&attr);
}
