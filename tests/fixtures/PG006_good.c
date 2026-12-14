#include <sys/neutrino.h>

int io_devctl(resmgr_context_t *ctp, io_devctl_t *msg, void *ocb)
{
    int rcvid = ctp->rcvid;
    switch (msg->i.dcmd) {
    case DCMD_TICK_STATS:
        return MsgReply(rcvid, EOK, &stats, sizeof stats);
    case DCMD_ARM:
        return MsgReply(rcvid, EOK, NULL, 0);
    default:
        return MsgError(rcvid, ENOTSUP);
    }
}
