#!/usr/bin/env python3
"""Host test of the GPU handover record (arch/ppc/xbox360/init.c).

At the start of entry(), before any other GPU access, the firmware reads
105 GPU registers once each and publishes them in /chosen as
xbox360-gpu-handover: pairs of 32-bit words, the register's byte offset
from XBOX360_GPU_BASE and the value read. The list is XenosGPU's register
dump (osx360-drivers XenosGPU/src/XenosGPU_Ring.cpp, kDumpRegisters), read
at every XenosGPU load since 2026-11-26 on both start routes without a read
error. Reads only.

The test checks in the source that the list is exactly that dump, that the
registers known to set a read error or to change state when read are not in
it, that the capture writes nothing and runs before the firmware's first
GPU access, and that the record runs once in arch_of_init. It then cuts the
capture and the record out of init.c as they are, compiles them for the
host against a simulated register file, and checks the reads made and the
property's bytes.

    python3 tests/xbox360-gpu-handover-test.py
"""
import os
import re
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "arch", "ppc", "xbox360", "init.c")

# XenosGPU's kDumpRegisters as the gpu thread gave it (2026-12-06 17:40).
EXPECTED = [int(x, 16) for x in """
    0004 00E0 00E4 00E8 00EC 00F0 00F4 0100 0104 0108
    010C 0110 0118 011C 01A8 0300 0700 0704 070C 0710
    0714 0718 0720 0754 0758 075C 0760 0764 0770 0774
    07B0 07C8 07CC 07D8 07DC 07F0 07F4 07F8 07FC 0E50
    0E6C 0E70 0E74 0E84 0ECC 0ED0 0ED4 0EDC 1100 110C
    1110 1134 1138 113C 1148 1160 1164 1168 116C 11FC
    15E0 15E4 15E8 15EC 15F0 15F4 15F8 15FC 1740 1800
    1804 1808 180C 1810 1814 1818 181C 1820 1824 1828
    182C 1830 1834 1838 1848 184C 1850 2054 2154 28A4
    28A8 28AC 2900 3214 3294 3300 3400 3408 340C 3C40
    3C44 3C48 3C4C 6110 8018
""".split()]

# A read error (RBBM_READ_ERROR named each), and the ports that change
# state when read (PFP data, ME RAM data, CP state debug).
NEVER = [0x87E4, 0x2908, 0x3C08, 0x3C10, 0x1180, 0x07E8, 0x07B4]

HEAD = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int phandle_t;
#define XBOX360_GPU_BASE ((uintptr_t)0xEC800000u)

/* The simulated register file: every read is logged; any write aborts. */
static unsigned int reads[512];
static int read_count;
static int have_chosen = 1;
static char prop_name[64];
static unsigned char prop_value[1024];
static int prop_len = -1, prop_calls;

static uint32_t value_of(unsigned int reg) { return 0xA5000000u ^ (reg * 0x10001u); }

static uint32_t in_be32(volatile uint32_t *a)
{
    uintptr_t reg = (uintptr_t)a - XBOX360_GPU_BASE;
    if (read_count >= 512)
        abort();
    reads[read_count++] = (unsigned int)reg;
    return value_of((unsigned int)reg);
}

static phandle_t find_dev(const char *path) { return strcmp(path, "/chosen") == 0 && have_chosen; }
static void set_property(phandle_t ph, const char *name, const char *buf, int len)
{
    if (!ph || len > 1024)
        abort();
    snprintf(prop_name, sizeof(prop_name), "%s", name);
    memcpy(prop_value, buf, len);
    prop_len = len;
    prop_calls++;
}
"""

TAIL = r"""
/* argv: have_chosen. Prints the reads, then the property's words in host order. */
int main(int argc, char **argv)
{
    have_chosen = argc > 1 ? atoi(argv[1]) : 1;
    xbox360_read_gpu_handover();
    xbox360_record_gpu_handover();
    printf("reads=");
    for (int i = 0; i < read_count; i++)
        printf("%s%x", i ? "," : "", reads[i]);
    printf("|name=%s|len=%d|calls=%d|words=", prop_calls ? prop_name : "-", prop_len, prop_calls);
    for (int i = 0; prop_len > 0 && i < prop_len / 4; i++) {
        uint32_t w;
        memcpy(&w, prop_value + 4 * i, 4);
        printf("%s%x", i ? "," : "", w);
    }
    printf("\n");
    return 0;
}
"""


def cut(text, pattern, what):
    m = re.search(pattern, text, re.S | re.M)
    if not m:
        raise SystemExit("init.c: %s not found" % what)
    return m.group(0)


def function(text, name):
    return cut(text, r"^static [^\n]*\n%s\(void\)\n\{\n.*?^\}\n" % re.escape(name), name)


def source_list(text):
    block = cut(text, r"^static const uint16_t xbox360_handover_regs\[\] = \{\n.*?^\};\n",
                "xbox360_handover_regs")
    return [int(x, 16) for x in re.findall(r"0x([0-9A-Fa-f]{4})\b", block)]


def build(tmp):
    text = open(SOURCE, encoding="ascii").read()
    parts = [
        cut(text, r"^static uint32_t\nxbox360_gpu_read\(unsigned int reg\)\n\{\n.*?^\}\n", "xbox360_gpu_read"),
        cut(text, r"^static const uint16_t xbox360_handover_regs\[\] = \{\n.*?^\};\n", "xbox360_handover_regs"),
        cut(text, r"^#define XBOX360_HANDOVER_COUNT \\\n.*?\n", "XBOX360_HANDOVER_COUNT"),
        cut(text, r"^static uint32_t xbox360_gpu_handover\[.*?\];\n", "xbox360_gpu_handover"),
        function(text, "xbox360_read_gpu_handover"),
        function(text, "xbox360_record_gpu_handover"),
    ]
    src = os.path.join(tmp, "handover.c")
    exe = os.path.join(tmp, "handover")
    with open(src, "w") as f:
        f.write(HEAD + "\n".join(parts) + TAIL)
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-funsigned-char",
                    "-fsanitize=address,undefined", "-o", exe, src], check=True)
    return exe


def source_checks():
    text = open(SOURCE, encoding="ascii").read()
    regs = source_list(text)
    checks = []
    checks.append(("the list is XenosGPU's 105 registers, in its order", regs == EXPECTED and len(regs) == 105))
    checks.append(("each once, 32-bit aligned, ascending", len(set(regs)) == len(regs) and
                   all(r % 4 == 0 for r in regs) and regs == sorted(regs)))
    checks.append(("none that sets a read error or changes state when read (%s)" %
                   " ".join("%04X" % r for r in NEVER), not set(NEVER) & set(regs)))
    checks.append(("the record is 32-bit words", re.search(
        r"^static uint32_t xbox360_gpu_handover\[2 \* XBOX360_HANDOVER_COUNT\];$", text, re.M) is not None))
    capture = function(text, "xbox360_read_gpu_handover")
    checks.append(("the capture only reads (xbox360_gpu_read, no write)",
                   "xbox360_gpu_read(" in capture and
                   not re.search(r"out_|_write|xbox360_gpu_write|\bset_", capture)))
    record = function(text, "xbox360_record_gpu_handover")
    checks.append(("the record touches no register",
                   not re.search(r"\b(in|out)_\w+\(|xbox360_gpu_(read|write)\(", record)))
    body = cut(text, r"^entry\(void\)\n\{\n.*?^\}\n", "entry")
    m = re.search(r"^    xbox360_read_gpu_handover\(\);\n", body, re.M)
    others = [x.start() for x in re.finditer(
        r"xbox360_read_video_geometry\(\);|\b(in|out)_\w+\(|xbox360_gpu_(read|write)\(", body)]
    checks.append(("entry() reads it before any other GPU access", m is not None and others and m.start() < min(others)))
    checks.append(("the capture runs once", text.count("xbox360_read_gpu_handover();") == 1))
    init = cut(text, r"^arch_of_init\(void\)\n\{\n.*?^\}\n", "arch_of_init")
    checks.append(("arch_of_init records it once, unconditionally",
                   re.search(r"^    xbox360_record_gpu_handover\(\);\n", init, re.M) is not None and
                   text.count("xbox360_record_gpu_handover();") == 1))
    checks.append(("the property name is written once", text.count('"xbox360-gpu-handover"') == 1))
    return checks


def main():
    failures = 0
    for what, ok in source_checks():
        print("%s %s" % ("ok  " if ok else "FAIL", what))
        failures += not ok

    def value_of(reg):
        return 0xA5000000 ^ ((reg * 0x10001) & 0xFFFFFFFF)

    with tempfile.TemporaryDirectory() as tmp:
        exe = build(tmp)
        for what, chosen in (("with /chosen", 1), ("no /chosen: no property, no fault", 0)):
            out = subprocess.run([exe, str(chosen)], capture_output=True, text=True, check=True).stdout.strip()
            f = dict(kv.split("=", 1) for kv in out.split("|"))
            reads = [int(x, 16) for x in f["reads"].split(",") if x]
            words = [int(x, 16) for x in f["words"].split(",") if x]
            want = [w for r in EXPECTED for w in (r, value_of(r))]
            ok = reads == EXPECTED
            if chosen:
                ok = ok and f["name"] == "xbox360-gpu-handover" and int(f["len"]) == 840 and \
                    int(f["calls"]) == 1 and words == want
            else:
                ok = ok and f["name"] == "-" and int(f["calls"]) == 0
            print("%s %s: %d reads, each listed register once in order; property %s, %s bytes" % (
                "ok  " if ok else "FAIL", what, len(reads), f["name"], f["len"]))
            failures += not ok

    # The bytes as the console stores them (big-endian), and how to read them back.
    sample = b"".join(struct.pack(">II", r, value_of(r)) for r in EXPECTED)
    back = [struct.unpack(">II", sample[i:i + 8]) for i in range(0, len(sample), 8)]
    ok = len(sample) == 840 and [r for r, _ in back] == EXPECTED
    print("%s decoding: 840 bytes, 105 (offset, value) pairs, big-endian" % ("ok  " if ok else "FAIL"))
    failures += not ok

    if failures:
        print("FAIL: %d" % failures)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
