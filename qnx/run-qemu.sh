#!/bin/sh
# Boot the pulseguard QNX 8.0 image under QEMU and capture the probe trace.
#
#   source $QNX_SDP/qnxsdp-env.sh
#   mkqnximage --args=qnx/mkqnximage.args --build
#   ./qnx/run-qemu.sh            # writes demo/qemu-trace.csv
#
# QEMU is the target the hackathon rules name ("No target hardware required;
# QEMU works"), so this is the reference way to run the QNX build end to end.
set -eu

IMAGE_DIR="${IMAGE_DIR:-$HOME/qnx800/quickstart}"
DISK="${DISK:-$IMAGE_DIR/output/disk-qemu.img}"
OUT="${OUT:-demo/qemu-trace.csv}"
QEMU="${QEMU:-qemu-system-x86_64}"

if [ ! -f "$DISK" ]; then
    echo "no QNX disk image at $DISK" >&2
    echo "build one with: mkqnximage --args=qnx/mkqnximage.args --build" >&2
    exit 1
fi

# -nographic keeps everything on stdio: the QNX console and the probe CSV share
# the serial line, which is why the trace is written to /dev/ser1 in rc.local.
# 5 s of run time, then the guest powers off (-no-reboot + the guest's shutdown).
timeout 60 "$QEMU" \
    -m 1024 \
    -smp 2 \
    -drive file="$DISK",format=raw,if=virtio \
    -nographic \
    -serial mon:stdio \
    -no-reboot 2>&1 | tee "$OUT.log" | awk '/^# pulseguard probe/{p=1} p' > "$OUT"

echo "trace written to $OUT"
[ -s "$OUT" ] || { echo "no trace captured: check $OUT.log" >&2; exit 1; }
python3 -m pulseguard report "$OUT" --profile qnx
