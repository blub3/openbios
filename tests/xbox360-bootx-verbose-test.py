#!/usr/bin/env python3
"""Host test of bootx_check_verbose_bootargs (arch/ppc/xbox360/macosx/bootx.c).

The firmware patches BootX into its verbose start when this check says so.
It must decide as BootX itself does (SetUpBootArgs in BootX-81's
bootx.tproj/sl.subproj/main.c, lines 894 to 930): an 's' or a 'v' counts only
after a '-' and before the next space, letters in either case.

The test cuts the function out of bootx.c as it is, compiles it for the host
with stand-ins for find_dev, get_property, tolower and isspace (the firmware's
own definitions: include/libc/string.h and libc/ctype.c), with unsigned char
as on PowerPC, and runs it on fixed words and on random ones against a model
of BootX's loop.

    python3 tests/xbox360-bootx-verbose-test.py [BOOTX_C]

With BOOTX_C (another bootx.c, for example the base's) it prints what that
version decides for the fixed words, and fails if it is not BootX's rule.
"""
import os
import random
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "arch", "ppc", "xbox360", "macosx", "bootx.c")

HARNESS_HEAD = r"""
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int phandle_t;

static char *test_args;   /* NULL: no property */

static phandle_t find_dev(const char *path) { (void)path; return 1; }

static char *get_property(phandle_t ph, const char *name, int *len)
{
    (void)ph; (void)len;
    return strcmp(name, "boot-args") == 0 ? test_args : NULL;
}

/* As include/libc/string.h with libc/ctype.c: tolower of A-Z only; space is
 * 9 to 13, 32 and 160. */
static unsigned char fw_tolower(unsigned char c) { return (c >= 'A' && c <= 'Z') ? c + 32 : c; }
static int fw_isspace(unsigned char c) { return (c >= 9 && c <= 13) || c == 32 || c == 160; }
#define tolower(c) fw_tolower(c)
#define isspace(c) fw_isspace(c)
"""

HARNESS_TAIL = r"""
/* One test per line on stdin: "-" for no property, else the value in hex. */
int main(void)
{
    char line[4096];
    while (fgets(line, sizeof(line), stdin)) {
        size_t n = strcspn(line, "\n");
        line[n] = '\0';
        if (strcmp(line, "-") == 0) {
            test_args = NULL;
        } else {
            static char buf[2048];
            size_t i;
            for (i = 0; 2 * i < n; i++) {
                unsigned int b;
                sscanf(line + 2 * i, "%2x", &b);
                buf[i] = (char)b;
            }
            buf[i] = '\0';
            test_args = buf;
        }
        printf("%d\n", bootx_check_verbose_bootargs());
    }
    return 0;
}
"""


def cut_function(text):
    m = re.search(r"static int\s*\nbootx_check_verbose_bootargs\(void\)\n\{\n.*?\n\}\n", text, re.S)
    if not m:
        raise SystemExit("bootx_check_verbose_bootargs not found")
    return m.group(0)


def build(bootx_c, tmp, name):
    func = cut_function(open(bootx_c, encoding="ascii").read())
    src = os.path.join(tmp, name + ".c")
    exe = os.path.join(tmp, name)
    with open(src, "w") as f:
        f.write(HARNESS_HEAD + func + HARNESS_TAIL)
    subprocess.run(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-funsigned-char",
                    "-fsanitize=address,undefined", "-o", exe, src], check=True)
    return exe


def run(exe, values):
    lines = ["-" if v is None else v.hex() for v in values]
    out = subprocess.run([exe], input="\n".join(lines) + "\n", capture_output=True,
                         text=True, check=True).stdout.split()
    assert len(out) == len(values)
    return [int(v) for v in out]


def bootx_model(value):
    """BootX-81 main.c lines 894 to 930: does the value make a text start?"""
    if value is None:
        return 0
    value = value.split(b"\0", 1)[0]
    dash = False
    for c in value:
        c = c + 32 if 0x41 <= c <= 0x5A else c
        if c == 0x2D:          # '-'
            dash = True
            continue
        if dash:
            if c in (0x73, 0x76):  # 's', 'v'
                return 1
            if 9 <= c <= 13 or c in (32, 160):
                dash = False
    return 0


# (value, BootX's answer, why)
FIXED = [
    (None, 0, "no property"),
    (b"", 0, "empty"),
    (b"-v", 1, "verbose"),
    (b"-s", 1, "single user"),
    (b"-V", 1, "upper case"),
    (b"-S", 1, "upper case"),
    (b"-x", 0, "safe mode is not verbose"),
    (b"-v -xecpudbg fw_mark=1", 1, "the console test's S2"),
    (b"-xecpudbg fw_mark=1", 0, "the console test's S1"),
    (b"-xecpudbg", 0, "a flag without s or v"),
    (b"-xesmcdbg", 1, "a flag with s: BootX starts in text too"),
    (b"-xedvddbg", 1, "a flag with v"),
    (b"xe_pmapstats=1", 0, "a switch with s, no dash (base: verbose)"),
    (b"osx360test=1", 0, "the withdrawn marker (base: verbose)"),
    (b"rd=/dev/disk1s3", 0, "a path with s (base: verbose)"),
    (b"debug=0x14e", 0, "nothing"),
    (b"debug=0x14e -v", 1, "-v after another word"),
    (b"-xecpudbg vm=1", 0, "a v after the dash word ended"),
    (b"- v", 0, "a space ends the dash word"),
    (b"-\tv", 0, "a tab ends it too"),
    (b"a-s", 1, "a dash inside a word starts one (as BootX)"),
    (b"-xe s", 0, "s after the space"),
    (b"--v", 1, "two dashes"),
    (b"-v\0garbage", 1, "only up to the end"),
    (b"x\0-v", 0, "nothing after the end counts"),
    (b"-\xa0v", 0, "160 is a space for the firmware"),
]


def main():
    failures = 0
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(sys.argv[1] if len(sys.argv) > 1 else SOURCE, tmp, "check")
        got = run(exe, [v for v, _, _ in FIXED])
        for (value, want, why), g in zip(FIXED, got):
            mark = "ok " if g == want else "FAIL"
            if g != want:
                failures += 1
            print("%s %-28r -> %d (BootX: %d) %s" % (mark, value, g, want, why))
            assert bootx_model(value) == want, value

        rng = random.Random(20261206)
        alphabet = b"-sSvVxX =\t\n1a/_e"
        values = [bytes(rng.choice(alphabet) for _ in range(rng.randrange(0, 24))) for _ in range(20000)]
        values += [bytes(rng.randrange(1, 256) for _ in range(rng.randrange(0, 12))) for _ in range(5000)]
        got = run(exe, values)
        bad = [(v, g) for v, g in zip(values, got) if g != bootx_model(v)]
        failures += len(bad)
        print("random values: %d, differing from BootX's rule: %d" % (len(values), len(bad)))
        for v, g in bad[:5]:
            print("   %r -> %d" % (v, g))
    if failures:
        print("FAIL: %d" % failures)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
