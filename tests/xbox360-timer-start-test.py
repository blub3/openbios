#!/usr/bin/env python3
"""Host test of the Xbox 360 firmware's starting time base count.

udelay (drivers/timer.c) waits timer_freq / 1000000 whole ticks per
microsecond. cpu_xenon_init (arch/ppc/xbox360/init.c) sets timer_freq to
XBOX360_TIMEBASE_FREQ, but arch_of_init calls the 1080p probe, which waits,
before it calls cpu_xenon_init. So the value timer_freq starts with is the
one the probe's waits count with, and it must be the same number.

    python3 tests/xbox360-timer-start-test.py [obj-ppc/openbios-xbox360.elf]

With a built firmware ELF (its .syms file beside it) it also reads the
starting value from the file itself.
"""
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(path):
    with open(os.path.join(ROOT, path), encoding="ascii") as f:
        return f.read()


def number(expr):
    """A number, or two numbers with / or * between them."""
    m = re.fullmatch(r"\s*(\d+)\s*(?:([/*])\s*(\d+)\s*)?", expr)
    if not m:
        raise SystemExit("not a plain number: %r" % expr)
    a = int(m.group(1))
    if m.group(2) == "/":
        return a // int(m.group(3))
    if m.group(2) == "*":
        return a * int(m.group(3))
    return a


def starting_values(timer_c):
    m = re.search(r"#ifdef CONFIG_XBOX360\n(.*?)#else\n(.*?)#endif", timer_c, re.S)
    if not m:
        raise SystemExit("drivers/timer.c: no CONFIG_XBOX360 starting value")
    vals = []
    for part in m.groups():
        d = re.findall(r"^unsigned long timer_freq = ([^;]+);", part, re.M)
        if len(d) != 1:
            raise SystemExit("drivers/timer.c: timer_freq defined %d times in a branch" % len(d))
        vals.append(number(d[0]))
    return vals


def from_elf(elf):
    syms = os.path.splitext(elf)[0] + ".syms"
    addr = None
    for line in open(syms):
        f = line.split()
        if len(f) >= 3 and f[2] == "timer_freq":
            addr = int(f[0], 16)
    if addr is None:
        raise SystemExit("%s: no timer_freq" % syms)
    d = open(elf, "rb").read()
    shoff, = struct.unpack_from(">I", d, 0x20)
    shentsize, shnum = struct.unpack_from(">HH", d, 0x2e)
    for i in range(shnum):
        h = struct.unpack_from(">IIIIIIIIII", d, shoff + i * shentsize)
        if h[1] == 1 and h[3] <= addr < h[3] + h[5]:   # PROGBITS holding it
            return struct.unpack_from(">I", d, h[4] + addr - h[3])[0]
    raise SystemExit("%s: timer_freq not in a section with contents" % elf)


def main():
    failures = 0
    xbox, other = starting_values(read("drivers/timer.c"))
    m = re.search(r"#define XBOX360_TIMEBASE_FREQ\s+(\d+)", read("arch/ppc/xbox360/xbox360.h"))
    declared = int(m.group(1))
    checks = [
        ("Xbox 360 starting value equals XBOX360_TIMEBASE_FREQ", xbox == declared,
         "%d, %d" % (xbox, declared)),
        ("whole ticks per microsecond", xbox % 1000000 == 0, "%d per us" % (xbox // 1000000)),
        ("other PowerPC targets keep 10000000 / 4", other == 2500000, "%d" % other),
    ]
    if len(sys.argv) > 1:
        v = from_elf(sys.argv[1])
        checks.append(("the built file starts with it", v == declared, "%d in %s" % (v, sys.argv[1])))
    for what, ok, detail in checks:
        print("%s %s: %s" % ("ok  " if ok else "FAIL", what, detail))
        failures += not ok
    if failures:
        print("FAIL: %d" % failures)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
