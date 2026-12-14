#include <pthread.h>
#include <sched.h>
#include <sys/neutrino.h>

void *control(void *arg)
{
    struct sched_param sp = {.sched_priority = 60};
    struct request msg;
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &sp);
    for (;;) {
        int rcvid = MsgReceive(chid, &msg, sizeof msg, NULL);
        if (rcvid > 0)
            MsgReply(rcvid, EOK, NULL, 0);
        step();
    }
}
