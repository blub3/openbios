#!/usr/bin/env python3
"""Host test of the quiet start (arch/ppc/xbox360/console.c, FW-13).

In a quiet start the firmware's own lines are kept in memory and not drawn;
the screen is cleared to black once, as before the first line.
xbox360_console_show() draws the kept lines and turns drawing on; it is
called by panic() and fatal_error() before their line, and when BootX is
put into its verbose start.

The test checks those calls in the source, then compiles console.c as it is
for the host, against stub headers and a simulated framebuffer, and checks:
a quiet run draws nothing but the clear; show() then gives exactly the
framebuffer of a run that draws every line at once; with more text than the
8192 kept characters, show() gives the framebuffer of the last 8192 drawn
at once; a second show() changes nothing; lines after show() are drawn.

    python3 tests/xbox360-quiet-start-test.py
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
XB = os.path.join(ROOT, "arch", "ppc", "xbox360")
failures = 0


def check(name, ok, detail=""):
    global failures
    print(("PASS " if ok else "FAIL ") + name + ((": " + detail) if detail and not ok else ""))
    if not ok:
        failures += 1


def body(src, name):
    m = re.search(r"\n%s\s*\([^)]*\)\s*\{(.*?)\n\}" % re.escape(name), src, re.S)
    return m.group(1) if m else ""


# --- the source ---
xbc = open(os.path.join(XB, "xbox360.c")).read()
for fn in ("panic", "fatal_error"):
    b = body(xbc, fn)
    i_show, i_print = b.find("xbox360_console_show();"), b.find("printk(")
    check(fn + " shows the kept lines before its own", 0 <= i_show < i_print, b.strip())
bootx = open(os.path.join(XB, "macosx", "bootx.c")).read()
m = re.search(r"if \(bootx_check_verbose_bootargs\(\)\) \{(.*?)//\s*\n\s*// Patch check", bootx, re.S)
check("BootX's verbose start shows the kept lines", bool(m) and "xbox360_console_show();" in m.group(1))
con = open(os.path.join(XB, "console.c")).read()
check("quiet is on from the start", re.search(r"static int quiet = 1;", con) is not None)
check("console_ops.putchar is the quiet-aware putchar",
      re.search(r"\.putchar\s*=\s*xbox360_putchar", con) is not None)

# --- compiled for the host ---
STUBS = {
    "config.h": "#define CONFIG_DEBUG_CONSOLE 1\n",
    "libopenbios/bindings.h": "",
    "libopenbios/console.h": "struct _console_ops { int (*putchar)(int); int (*availchar)(void); int (*getchar)(void); };\n",
    "drivers/drivers.h": "",
    "libc/byteorder.h": "#define __cpu_to_le32(x) (x)\n",
    "xbox360.h": "extern unsigned int fake_fb[];\n"
                 "#define XBOX360_FB_BASE ((unsigned long)fake_fb)\n"
                 "extern unsigned int xbox360_video_width, xbox360_video_height;\n"
                 "void xbox360_console_show(void);\n",
}
HARNESS = r"""
#include <stdio.h>
#include <string.h>
#include "libopenbios/console.h"
#define FB_WORDS (1u << 16)
unsigned int fake_fb[FB_WORDS];
unsigned int xbox360_video_width = 128, xbox360_video_height = 64;
extern struct _console_ops xbox360_console_ops;
void xbox360_console_show(void);
void xbox360_console_test_reset(int q);
static unsigned long sum(void) { unsigned long s = 0; for (unsigned i = 0; i < FB_WORDS; i++) s = s * 31 + fake_fb[i] + i; return s; }
static unsigned nonzero(void) { unsigned n = 0; for (unsigned i = 0; i < FB_WORDS; i++) n += fake_fb[i] == 0xFFFFFFFFu; return n; }
static unsigned untouched(void) { unsigned n = 0; for (unsigned i = 0; i < FB_WORDS; i++) n += fake_fb[i] == 0x55555555u; return n; }
static void put(const char *t, unsigned n) { for (unsigned i = 0; i < n; i++) xbox360_console_ops.putchar((unsigned char)t[i]); }
static char big[20000];
int main(void) {
    const char *t = "Memory: 512M\nPowerPC,Xenon PVR 0x710800\nPatching BootX\n";
    unsigned n = strlen(t);
    for (unsigned i = 0; i < sizeof(big); i++) big[i] = (i % 61 == 60) ? '\n' : (char)(33 + i % 90);
    /* reference: drawing on from the first line */
    xbox360_console_test_reset(0); memset(fake_fb, 0x55, sizeof(fake_fb)); put(t, n);
    unsigned long ref = sum(); unsigned ref_nz = nonzero();
    /* quiet, then show */
    xbox360_console_test_reset(1); memset(fake_fb, 0x55, sizeof(fake_fb)); put(t, n);
    unsigned quiet_nz = nonzero(); unsigned quiet_left = untouched();
    xbox360_console_show(); unsigned long shown = sum();
    xbox360_console_show(); unsigned long again = sum();
    put("x", 1); unsigned long after = sum();
    /* more than the kept 8192 */
    xbox360_console_test_reset(0); memset(fake_fb, 0x55, sizeof(fake_fb)); put(big + sizeof(big) - 8192, 8192);
    unsigned long ref_big = sum();
    xbox360_console_test_reset(1); memset(fake_fb, 0x55, sizeof(fake_fb)); put(big, sizeof(big));
    unsigned quiet_big_nz = nonzero(); xbox360_console_show(); unsigned long shown_big = sum();
    printf("%u %u %d %d %d %d %u %d\n", ref_nz, quiet_nz, shown == ref, again == shown, after != shown,
           shown_big == ref_big, quiet_big_nz, quiet_left == FB_WORDS - 128u * 64u);
    return 0;
}
"""
RESET = r"""
void xbox360_console_test_reset(int q)
{
    init = 0; quiet = q; kept_next = 0; kept_count = 0;
}
"""
with tempfile.TemporaryDirectory() as tmp:
    for name, text in STUBS.items():
        os.makedirs(os.path.dirname(os.path.join(tmp, name)), exist_ok=True)
        open(os.path.join(tmp, name), "w").write(text)
    shutil.copy(os.path.join(XB, "console.c"), os.path.join(tmp, "console.c"))
    with open(os.path.join(tmp, "console.c"), "a") as f:
        f.write(RESET)
    open(os.path.join(tmp, "harness.c"), "w").write(HARNESS)
    exe = os.path.join(tmp, "t")
    r = subprocess.run(["cc", "-std=gnu99", "-O1", "-Wall", "-I", tmp, "-o", exe,
                        os.path.join(tmp, "console.c"), os.path.join(tmp, "harness.c")],
                       capture_output=True, text=True)
    check("console.c compiles for the host", r.returncode == 0, r.stderr[-2000:])
    if r.returncode == 0:
        out = subprocess.run([exe], capture_output=True, text=True).stdout.split()
        ref_nz, quiet_nz, shown_eq, again_eq, after_ne, big_eq, quiet_big_nz, cleared = out
        check("a drawing run draws the text (white words)", int(ref_nz) > 0, ref_nz)
        check("a quiet run sets no pixel (no white word)", quiet_nz == "0", quiet_nz)
        check("a quiet run still clears every pixel of the screen (no leftover shows)", cleared == "1")
        check("show() gives exactly the drawing run's framebuffer", shown_eq == "1")
        check("a second show() changes nothing", again_eq == "1")
        check("a line after show() is drawn", after_ne == "1")
        check("over 8192 characters: nothing drawn while quiet", quiet_big_nz == "0", quiet_big_nz)
        check("over 8192 characters: show() draws the last 8192", big_eq == "1")

print("%d failures" % failures)
sys.exit(1 if failures else 0)
