#include <sys/neutrino.h>

void server_loop(int chid)
{
    struct request msg;
    int rcvid;

    for (;;) {
        rcvid = MsgReceive(chid, &msg, sizeof msg, NULL);
        handle_request(&msg);
    }
}
