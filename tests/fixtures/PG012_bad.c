#include <signal.h>
#include <stdio.h>

static void on_fault(int sig)
{
    printf("fault %d\n", sig);
}

void install(void)
{
    signal(SIGSEGV, on_fault);
}
