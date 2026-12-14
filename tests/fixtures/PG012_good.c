#include <signal.h>

static volatile sig_atomic_t fault_flag;

static void on_fault(int sig)
{
    fault_flag = sig;
}

void install(void)
{
    signal(SIGSEGV, on_fault);
}
