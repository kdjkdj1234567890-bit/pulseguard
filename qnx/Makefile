# pulseguard — QNX 8.0 real-time hazard audit
# This is the target build. The host build (unit tests, CLI, demo traces) is ../Makefile.
#
#   source $QNX_SDP/qnxsdp-env.sh
#   make -f qnx/Makefile                # x86_64 target (QEMU)
#   make -f qnx/Makefile ARCH=gcc_ntoaarch64le   # ARM target (Raspberry Pi 5)
#
# qcc picks the SDP's target libraries; nothing here is host-specific.

QNX_SDP ?= $(HOME)/qnx800
ARCH    ?= gcc_ntox86_64
CC      := qcc -V$(ARCH)
CFLAGS  ?= -O2 -g -std=c11 -Wall -Wextra -Wno-unused-parameter
CPPFLAGS ?= -Isrc/include -Isrc/core
LDLIBS  ?= -lm

TARGET  := build/safety_loop_qnx
SRCS    := src/platform/qnx/pg_platform_qnx.c src/core/pg_probe.c src/examples/safety_loop.c
HDRS    := src/include/pg_platform.h src/core/pg_probe.h

.PHONY: all clean check-env install-image

all: $(TARGET)

$(TARGET): $(SRCS) $(HDRS)
	@mkdir -p build
	$(CC) $(CFLAGS) $(CPPFLAGS) $(SRCS) -o $@ $(LDLIBS)
	@echo "built $(TARGET) for $(ARCH)"
	@usemsg $(TARGET) 2>/dev/null | head -2 || true

check-env:
	@if [ ! -f "$(QNX_SDP)/qnxsdp-env.sh" ]; then \
		echo "QNX SDP 8.0 not found at $(QNX_SDP)."; \
		echo "Install it with QNX Software Center (see docs/QNX.md) or set QNX_SDP=..."; \
		exit 1; \
	fi

# Copy the binary and the image recipe into a QEMU build tree created by mkqnximage.
install-image: $(TARGET)
	@if [ -z "$(IMAGE)" ]; then echo "usage: make -f qnx/Makefile install-image IMAGE=~/qnx800/quickstart"; exit 1; fi
	cp $(TARGET) $(IMAGE)/output/scripts/ 2>/dev/null || cp $(TARGET) $(IMAGE)/output/
	@echo "now run: mkqnximage --build --type=qemu --arch=x86_64 --data-size=512M"

clean:
	rm -f $(TARGET)
