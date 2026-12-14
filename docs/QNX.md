# Building and running pulseguard on QNX 8.0

Two artefacts are involved: the **host side** (the CLI, Python, runs anywhere) and the **target side**
(`safety_loop` + `libpulseguard`, cross-built with `qcc`).

## 0. Licence

QNX SDP 8.0 is free for non-commercial use through [QNX Everywhere](https://qnx.software/en/developers/get-started/qnx-everywhere).
A myQNX account is required and the licence must show **Deployed** in myQNX License Manager before
`qcc` will build. The 8.0 licence key has the form `XXXX-XXXX-XXXX-XXXX-XXXX`; the serial number in the
account page is *not* a licence key.

## 1. Install the SDP (host)

```bash
# download the QNX Software Center for Linux from qnx.com/download, then
chmod +x qnx-setup-*-lin.run && ./qnx-setup-*-lin.run     # installs to ~/qnx
~/qnx/qnxsoftwarecenter/qnxsoftwarecenter_clt -myqnx.user "$MYQNX_USER" -myqnx.password "$MYQNX_PW" \
    -addLicenseKey "$QNX_LICENSE_KEY"
~/qnx/qnxsoftwarecenter/qnxsoftwarecenter_clt -myqnx.user "$MYQNX_USER" -myqnx.password "$MYQNX_PW" \
    -cleanInstall -mirrorBaseline qnx800 -installBaseline com.qnx.qnx800 -destination ~/qnx800
```

The command-line install is the same one QNX documents for CI; `-mirror` must run at least once or the
target packages stay invisible.

## 2. Cross-build the target binary

```bash
source ~/qnx800/qnxsdp-env.sh
cd pulseguard
make -f qnx/Makefile                        # x86_64 (QEMU)
make -f qnx/Makefile ARCH=gcc_ntoaarch64le  # ARM (Raspberry Pi 5)
```

`qnx/Makefile` compiles exactly three files:

| file | why it is in the target |
|---|---|
| `src/platform/qnx/pg_platform_qnx.c` | channel + pulse + absolute `CLOCK_MONOTONIC` timer + `TraceEvent` |
| `src/core/pg_probe.c` | the CSV writer, portable C11 |
| `src/examples/safety_loop.c` | the demo loop (replace with your own application) |

Nothing in the build depends on the host: `qcc` resolves the target libraries from the SDP.

## 3. Run it under QEMU

```bash
mkqnximage --args=qnx/mkqnximage.args --build      # creates ~/qnx800/quickstart/output/disk-qemu.img
./qnx/run-qemu.sh                                   # boots it, captures the trace, reports
```

`qnx/mkqnximage.args` builds an x86_64 QEMU image whose `rc.local` runs:

```
/proc/boot/safety_loop --label qemu-target --duration-ms 5000 --trace /dev/ser1
```

so the CSV trace comes out of the serial port at 115200 baud and `run-qemu.sh` tees it into
`demo/qemu-trace.csv`. `pulseguard report demo/qemu-trace.csv --profile qnx` then applies the 1 kHz
design target with real QNX scheduling behind it.

## 4. Run it on a Raspberry Pi 5

The same binary, built with `ARCH=gcc_ntoaarch64le`, runs on the Pi 5 BSP (`qnx-ports` publishes
`build-files` for it). Copy it over and start it from the serial console:

```bash
scp build/safety_loop_qnx root@<pi>:/tmp/
ssh root@<pi> '/tmp/safety_loop_qnx --label pi5 --duration-ms 30000 --trace /dev/shmem/pi5.csv'
scp root@<pi>:/dev/shmem/pi5.csv demo/pi5.csv
pulseguard report demo/pi5.csv --profile qnx
```

Writing the trace to `/dev/shmem` rather than to the SD card matters: an SD write from inside the loop
is exactly the `PG011` hazard, and it would show up as a 10 ms outlier that has nothing to do with your
controller.

## 5. Keep the probe in the image

`pg_probe_record()` costs one clock read and one buffered `fwrite` per tick. Keep the probe compiled in
and gate the file at run time:

```c
pg_config cfg = { .trace_path = getenv("PULSEGUARD_TRACE"), .period_ns = 1000000, .flush_every = 200 };
```

With `PULSEGUARD_TRACE` unset the probe writes to `stdout`, which is the serial console — useful on a
bench, and harmless in the field if the console is not connected. For long runs, flush every few
hundred ticks; the probe never allocates per tick and never blocks on the file (a full trace buffer is a
`write()` to `io-blk`, see `PG011` — use `/dev/shmem` or a pipe).

## 6. Correlate with the system profiler

`pg_platform_mark(code, data)` calls `TraceEvent(_NTO_TRACE_INSERTUSRSTREVENT, ...)`. With
`tracelogger` running, those marks appear next to kernel scheduling events, so a safe-stop in the probe
trace can be read against the thread that was actually running:

```bash
tracelogger -s 20 -f /dev/shmem/trace.kev
traceprinter /dev/shmem/trace.kev | grep -i pulseguard
```
