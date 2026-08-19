# =============================================================================
# frame_codec -- host build.
#
#   make            build + run the self-test
#   make test       same
#   make table      regenerate frame_table.h / .npz / .json (default n=32 m=64 eqnorm)
#   make dump       print the cross-language vector dump on stdout
#   make size       report .text/.rodata/.bss of the codec objects
#   make clean
#
# Cross-compiling for the MCUs is NOT done here -- see impl/README.md, "Building for
# the MCU", which gives the arm-none-eabi-gcc flags for the three targets.  This
# Makefile exists so that the codec can be tested on a laptop before any hardware is
# wired, which is the point of the whole impl/ directory.
# =============================================================================

CC      ?= gcc
PY      ?= python3
CSTD    ?= -std=c99
WARN    ?= -Wall -Wextra -Wpedantic -Wshadow -Wconversion -Wsign-conversion \
           -Wstrict-prototypes -Wmissing-prototypes -Wcast-align
OPT     ?= -O2
DEFS    ?= -DFC_WITH_BUILTIN_TABLE
CFLAGS  ?= $(CSTD) $(WARN) $(OPT) $(DEFS)
LDLIBS  ?= -lm

SRC     := frame_codec.c
HDR     := frame_codec.h frame_table.h
TESTSRC := test_frame_codec.c

.PHONY: all test dump table size clean

all: test

frame_table.h frame_table.npz: frame_table_gen.py
	$(PY) frame_table_gen.py

table:
	$(PY) frame_table_gen.py

test_frame_codec: $(SRC) $(TESTSRC) $(HDR)
	$(CC) $(CFLAGS) -o $@ $(SRC) $(TESTSRC) $(LDLIBS)

test: test_frame_codec
	./test_frame_codec

dump: test_frame_codec
	@./test_frame_codec --dump 4

# Footprint of the codec alone, with the table, at -Os (what a firmware build sees).
size: $(SRC) $(HDR)
	$(CC) $(CSTD) $(DEFS) -Os -c frame_codec.c -o /tmp/frame_codec_os.o
	@echo "--- frame_codec.c at -Os (host ABI; MCU numbers differ, see README) ---"
	@size -t /tmp/frame_codec_os.o || true

clean:
	rm -f test_frame_codec /tmp/frame_codec_os.o
