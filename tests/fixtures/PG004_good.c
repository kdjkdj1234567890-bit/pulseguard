#include <sys/neutrino.h>

void server_loop(int chid)
{
    struct request msg;
    int rcvid;

    for (;;) {
        rcvid = MsgReceive(chid, &msg, sizeof msg, NULL);
        if (rcvid < 0)
            continue;
        if (handle_request(&msg) != 0)
            MsgError(rcvid, ENOSYS);
        else
            MsgReply(rcvid, EOK, NULL, 0);
    }
}
