# pulseguard - host build.
#
#   make            build the demo application with the POSIX platform layer
#   make demo       build and run the three demo scenarios, writing demo/*.csv
#   make test       run the CLI self-test (rule fixtures)
#   make CC="qcc -Vgcc_ntox86_64" ...   not used: the QNX build lives in qnx/Makefile
#
# The C code needs a C11 compiler with pthreads. The Python side needs python3 and
# the tree-sitter wheels from pyproject.toml.

CC      ?= cc
CFLAGS  ?= -O2 -std=c11 -Wall -Wextra -Wno-unused-parameter
CPPFLAGS?= -Isrc/include -Isrc/core
LDLIBS  ?= -pthread -lm

BUILD   := build
PLAT    := src/platform/posix/pg_platform_posix.c
CORE    := src/core/pg_probe.c
EXAMPLES:= src/examples/safety_loop.c

.PHONY: all clean demo test install-dev

all: $(BUILD)/safety_loop

$(BUILD)/safety_loop: $(PLAT) $(CORE) $(EXAMPLES) src/include/pg_platform.h src/core/pg_probe.h
	@mkdir -p $(BUILD)
	$(CC) $(CFLAGS) $(CPPFLAGS) $(PLAT) $(CORE) $(EXAMPLES) -o $@ $(LDLIBS)

demo: $(BUILD)/safety_loop
	@mkdir -p demo
	$(BUILD)/safety_loop --label baseline --duration-ms 3000 --overwrite on --io on --pi off \
		--logger-hold-us 20000 --safestop-factor 5 --budget-us 900 --trace demo/baseline.csv
	$(BUILD)/safety_loop --label fixed --duration-ms 3000 --overwrite off --io off --pi on \
		--logger-hold-us 500 --safestop-factor 20 --budget-us 1500 --trace demo/fixed.csv
	python3 -m pulseguard report demo/baseline.csv --profile host --html demo/baseline.html || true
	python3 -m pulseguard report demo/fixed.csv    --profile host --html demo/fixed.html

test:
	python3 -m pulseguard selftest

install-dev:
	python3 -m pip install -e .[dev]

clean:
	rm -rf $(BUILD) demo/*.csv demo/*.html
