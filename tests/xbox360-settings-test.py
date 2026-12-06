#!/usr/bin/env python3
"""Host test of the firmware's settings slot (arch/ppc/xbox360/settings.c).

    python3 tests/xbox360-settings-test.py [obj-ppc/openbios-xbox360.elf]

settings.c is compiled for the host as it is, with small stand-ins for the
firmware's property and print functions, under the address and undefined
behaviour sanitizers. Then:

  parse   fixed cases with the expected result, and 20000 random slots; the
          C parser and utils/xbox360-settings.py must agree on every one, and
          an accepted value must keep every rule;
  apply   what xbox360_settings_apply does with the firmware: with an empty
          slot nothing at all (no lookup, no property, no line on the screen);
          with boot-args, /options and /chosen once; a value typed at the
          prompt is kept; a bad slot sets no boot-args;
  tool    the tool on a small made-up ELF: it changes only the text area and
          refuses what the firmware would refuse.

With a firmware ELF: the slot is there exactly once and empty, and a copy with
boot-args differs from it only in the text area.
"""
import argparse
import importlib.util
import os
import random
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("settings_tool", root / "utils/xbox360-settings.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

failures = 0


def check(ok, what):
    global failures
    print(("ok    " if ok else "FAIL  ") + what)
    if not ok:
        failures += 1


STUB_CONFIG = """
#include <stdio.h>
#include <string.h>
#define printk test_printk
int test_printk(const char *fmt, ...);
"""

STUB_BINDINGS = """
typedef unsigned long phandle_t;
phandle_t find_dev(const char *path);
char *get_property(phandle_t ph, const char *name, int *retlen);
void set_property(phandle_t ph, const char *name, const char *buf, int len);
"""

HARNESS = r"""
#include <stdarg.h>
#include <stdlib.h>
#include "config.h"
#include "libopenbios/bindings.h"
#include "xbox360/settings.h"

static int have_options = 1;
static char typed[64];
static int calls;

int test_printk(const char *fmt, ...)
{
    va_list ap;
    char line[512];
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    calls++;
    printf("printk %s", line);
    return 0;
}

phandle_t find_dev(const char *path)
{
    calls++;
    printf("find_dev %s\n", path);
    if (strcmp(path, "/options") == 0)
        return have_options ? 1 : 0;
    if (strcmp(path, "/chosen") == 0)
        return 2;
    return 0;
}

char *get_property(phandle_t ph, const char *name, int *retlen)
{
    calls++;
    printf("get_property %lu %s\n", ph, name);
    if (ph == 1 && strcmp(name, "boot-args") == 0) {
        *retlen = (int)strlen(typed) + 1;
        return typed;
    }
    return NULL;
}

void set_property(phandle_t ph, const char *name, const char *buf, int len)
{
    calls++;
    if (len < 1 || buf[len - 1] != '\0' || (int)strlen(buf) != len - 1) {
        printf("set_property %lu %s BADLEN %d\n", ph, name, len);
        return;
    }
    printf("set_property %lu %s [%s]\n", ph, name, buf);
}

int main(int argc, char **argv)
{
    unsigned char slot[XBOX360_SETTINGS_SLOT_SIZE];

    if (argc >= 2 && strcmp(argv[1], "parse") == 0) {
        /* Slots of 256 bytes on stdin; one line per slot. */
        while (fread(slot, 1, sizeof(slot), stdin) == sizeof(slot)) {
            char *args = malloc(XBOX360_SETTINGS_ARGS_SIZE);
            int r = xbox360_settings_parse((const char *)slot, sizeof(slot), args,
                                           XBOX360_SETTINGS_ARGS_SIZE);
            printf("%d|%s\n", r, args);
            free(args);
        }
        /* The wrong length and a short buffer are refused. */
        {
            char args[XBOX360_SETTINGS_ARGS_SIZE];
            int a = xbox360_settings_parse((const char *)slot, sizeof(slot) - 1, args, sizeof(args));
            int b = xbox360_settings_parse((const char *)slot, sizeof(slot), args, sizeof(args) - 1);
            printf("sizes %d %d [%s]\n", a, b, args);
        }
        return 0;
    }
    if (argc >= 3 && strcmp(argv[1], "apply") == 0) {
        /* argv[2]: options or none; argv[3]: the value typed at the prompt. */
        have_options = strcmp(argv[2], "none") != 0;
        if (argc >= 4)
            snprintf(typed, sizeof(typed), "%s", argv[3]);
        if (fread(&xbox360_settings_slot, 1, sizeof(xbox360_settings_slot), stdin) != sizeof(xbox360_settings_slot))
            return 2;
        xbox360_settings_apply();
        printf("first %d\n", calls);
        xbox360_settings_apply();
        printf("second %d\n", calls);
        return 0;
    }
    if (argc >= 2 && strcmp(argv[1], "tag") == 0) {
        printf("%d %d\n", (int)sizeof(xbox360_settings_slot),
               memcmp(xbox360_settings_slot.tag, "OSX360-SETTINGS", 16) == 0);
        return 0;
    }
    return 2;
}
"""


def build(work):
    inc = work / "inc"
    (inc / "libopenbios").mkdir(parents=True)
    (inc / "libc").mkdir()
    (inc / "config.h").write_text(STUB_CONFIG)
    (inc / "libopenbios/bindings.h").write_text(STUB_BINDINGS)
    (inc / "libc/vsprintf.h").write_text("")
    (work / "harness.c").write_text(HARNESS)
    exe = work / "settings-host"
    cc = os.environ.get("CC", "cc")
    cmd = [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-g", "-O1",
           "-fsanitize=address,undefined", "-fno-sanitize-recover=all",
           "-I", str(inc), "-I", str(root / "arch/ppc"),
           str(root / "arch/ppc/xbox360/settings.c"), str(work / "harness.c"), "-o", str(exe)]
    subprocess.run(cmd, check=True)
    return exe


def slot_with(text: bytes, tail: bytes = b"") -> bytes:
    body = (text + tail)[:tool.TEXT_SIZE]
    return tool.TAG + body.ljust(tool.TEXT_SIZE, b"\0")


FIXED = [
    ("as built", slot_with(b""), tool.EMPTY, ""),
    ("-v", slot_with(b"boot-args=-v"), tool.SET, "-v"),
    ("-v and a newline", slot_with(b"boot-args=-v\n"), tool.SET, "-v"),
    ("two words", slot_with(b"boot-args=-v osx360test=1"), tool.SET, "-v osx360test=1"),
    ("a path and a number", slot_with(b"boot-args=rd=/dev/disk0s3 debug=0x14e,a:b_c.d"), tool.SET,
     "rd=/dev/disk0s3 debug=0x14e,a:b_c.d"),
    ("127 characters", slot_with(b"boot-args=" + b"a" * 127), tool.SET, "a" * 127),
    ("128 characters", slot_with(b"boot-args=" + b"a" * 128), tool.VALUE, ""),
    ("empty value", slot_with(b"boot-args="), tool.VALUE, ""),
    ("space first", slot_with(b"boot-args= -v"), tool.VALUE, ""),
    ("space last", slot_with(b"boot-args=-v "), tool.VALUE, ""),
    ("two spaces", slot_with(b"boot-args=-v  -s"), tool.VALUE, ""),
    ("a quote", slot_with(b'boot-args="-v"'), tool.VALUE, ""),
    ("a backslash", slot_with(b"boot-args=a\\b"), tool.VALUE, ""),
    ("a semicolon", slot_with(b"boot-args=-v;reboot"), tool.VALUE, ""),
    ("CR LF", slot_with(b"boot-args=-v\r\n"), tool.BYTE, ""),
    ("a tab", slot_with(b"boot-args=-v\t"), tool.BYTE, ""),
    ("UTF-8", slot_with("boot-args=ä".encode()), tool.BYTE, ""),
    ("DEL", slot_with(b"boot-args=-v\x7f"), tool.BYTE, ""),
    ("only a newline", slot_with(b"\n"), tool.LINE, ""),
    ("an empty line after", slot_with(b"boot-args=-v\n\n"), tool.LINE, ""),
    ("an empty line before", slot_with(b"\nboot-args=-v"), tool.LINE, ""),
    ("no =", slot_with(b"boot-args"), tool.LINE, ""),
    ("no name", slot_with(b"=-v"), tool.LINE, ""),
    ("capital letter", slot_with(b"Boot-args=-v"), tool.LINE, ""),
    ("space before =", slot_with(b"boot-args =-v"), tool.LINE, ""),
    ("a ? in the name", slot_with(b"auto-boot?=false"), tool.LINE, ""),
    ("a name of 32", slot_with(b"a" * 32 + b"=1"), tool.LINE, ""),
    ("a name of 31, not known", slot_with(b"a" * 31 + b"=1"), tool.NAME, ""),
    ("boot-command", slot_with(b"boot-command=mac-boot"), tool.NAME, ""),
    ("boot-arg", slot_with(b"boot-arg=-v"), tool.NAME, ""),
    ("given twice", slot_with(b"boot-args=-v\nboot-args=-s"), tool.TWICE, ""),
    ("bytes after the end", slot_with(b"boot-args=-v", b"\0x"), tool.TAIL, ""),
    ("only bytes after the end", slot_with(b"", b"\0\0\x01"), tool.TAIL, ""),
    ("no end", tool.TAG + b"b" * tool.TEXT_SIZE, tool.NO_END, ""),
    ("no end, a valid start", tool.TAG + (b"boot-args=" + b"v" * 300)[:tool.TEXT_SIZE], tool.NO_END, ""),
]
for i in range(16):
    bad = bytearray(slot_with(b"boot-args=-v"))
    bad[i] ^= 0x01
    FIXED.append(("tag byte %d changed" % i, bytes(bad), tool.BAD_TAG, ""))


def random_slot(rng):
    alphabet = (b"boot-args=" * 3 + b"abcxyzABZ0189 -_=.,:/\n\n" + bytes([0, 0x0D, 0x09, 0x7F, 0x80, 0xFF, 0x22, 0x3F]))
    kind = rng.random()
    if kind < 0.3:
        text = b"boot-args=" + bytes(rng.choice(alphabet) for _ in range(rng.randint(0, 140)))
    elif kind < 0.5:
        text = b"boot-args=" + bytes(rng.choice(b"abc -=/") for _ in range(rng.randint(0, 130)))
    elif kind < 0.6:
        text = b"boot-args=-v\nboot-args=" + bytes(rng.choice(b"abc -") for _ in range(rng.randint(0, 5)))
    else:
        text = bytes(rng.choice(alphabet) for _ in range(rng.randint(0, 260)))
    body = text[:tool.TEXT_SIZE].ljust(tool.TEXT_SIZE, b"\0")
    if rng.random() < 0.05:
        body = bytearray(body)
        body[rng.randrange(tool.TEXT_SIZE)] = rng.randrange(256)
        body = bytes(body)
    tag = tool.TAG
    if rng.random() < 0.02:
        tag = bytearray(tag)
        tag[rng.randrange(16)] = rng.randrange(256)
        tag = bytes(tag)
    return tag + body


def value_keeps_rules(value):
    return (1 <= len(value) <= 127 and value[0] != " " and value[-1] != " " and "  " not in value
            and all(c in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_=.,:/" for c in value))


def run_parse(exe, slots):
    out = subprocess.run([str(exe), "parse"], input=b"".join(slots), stdout=subprocess.PIPE, check=True).stdout
    lines = out.decode("latin-1").split("\n")
    results = []
    for line in lines[:len(slots)]:
        code, _, value = line.partition("|")
        results.append((int(code), value))
    return results, lines[len(slots)]


def test_parse(exe):
    results, sizes = run_parse(exe, [s for _, s, _, _ in FIXED])
    for (name, slot, want, value), got in zip(FIXED, results):
        py = tool.parse_slot(slot)
        check(got == (want, value) and py == (want, value),
              "parse %-26s C %s, tool %s, expected %s" % (name, got, py, (want, value)))
    check(sizes == "sizes -1 -1 []", "parse refuses a slot of 255 bytes and a buffer of 127: " + sizes)

    rng = random.Random(20261206)
    slots = [random_slot(rng) for _ in range(20000)]
    results, _ = run_parse(exe, slots)
    differ = [(s, r, tool.parse_slot(s)) for s, r in zip(slots, results) if r != tool.parse_slot(s)]
    seen = {}
    for r in results:
        seen[r[0]] = seen.get(r[0], 0) + 1
    check(not differ, "parse: C and the tool agree on 20000 random slots (results %s)%s"
          % (dict(sorted(seen.items())), "" if not differ else "; first: %r" % (differ[0],)))
    bad = [r for r in results if r[0] == tool.SET and not value_keeps_rules(r[1])]
    check(not bad and seen.get(tool.SET, 0) > 100,
          "parse: every accepted value keeps the rules (%d accepted)" % seen.get(tool.SET, 0))
    check(all(r[1] == "" for r in results if r[0] != tool.SET), "parse: a refused slot leaves boot_args empty")


def run_apply(exe, slot, options="options", typed=""):
    cmd = [str(exe), "apply", options] + ([typed] if typed else [])
    return subprocess.run(cmd, input=slot, stdout=subprocess.PIPE, check=True).stdout.decode()


def test_apply(exe):
    out = run_apply(exe, slot_with(b""))
    check(out == "first 0\nsecond 0\n", "apply, slot as built: no call at all: %r" % out)

    out = run_apply(exe, slot_with(b"boot-args=-v osx360test=1"))
    want = ("find_dev /options\nget_property 1 boot-args\nset_property 1 boot-args [-v osx360test=1]\n"
            "printk Settings: boot-args \"-v osx360test=1\"\nfind_dev /chosen\n"
            "set_property 2 xbox360-settings [boot-args -v osx360test=1]\nfirst 6\nsecond 6\n")
    check(out == want, "apply, boot-args: /options set, /chosen records it, once: %r" % out)

    out = run_apply(exe, slot_with(b"boot-args=-v"), typed="-s")
    check("set_property 1 " not in out and "[kept the prompt's boot-args]" in out and "second 5" in out,
          "apply, a value typed at the prompt is kept: %r" % out)

    out = run_apply(exe, slot_with(b"boot-args=-v\nboot-args=-s"))
    check("/options" not in out and "[ignored: a name given twice]" in out and "set_property 1 " not in out,
          "apply, bad slot: no boot-args, the reason recorded: %r" % out)

    bad = bytearray(slot_with(b"boot-args=-v"))
    bad[3] = ord("x")
    out = run_apply(exe, bytes(bad))
    check("[ignored: no tag]" in out and "set_property 1 " not in out, "apply, damaged tag: %r" % out)

    out = run_apply(exe, slot_with(b"boot-args=-v"), options="none")
    check("[ignored: no /options]" in out and "set_property 1 " not in out, "apply, no /options: %r" % out)

    out = subprocess.run([str(exe), "tag"], stdout=subprocess.PIPE, check=True).stdout.decode()
    check(out == "256 1\n", "the slot as compiled: 256 bytes, tag OSX360-SETTINGS: %r" % out)


def fake_elf(slot_count=1, slot_text=b""):
    head = bytearray(b"\x7fELF\x01\x02\x01" + b"\0" * 9 + b"\x00\x02\x00\x14" + b"\0" * 32)
    body = bytes(range(256)) * 8
    slots = b"".join(tool.TAG + slot_text.ljust(tool.TEXT_SIZE, b"\0") + b"pad!" for _ in range(slot_count))
    return bytes(head) + body + slots + body


def test_tool(work):
    script = root / "utils/xbox360-settings.py"
    src = work / "fake.elf"
    src.write_bytes(fake_elf())
    out = work / "fake-v.elf"
    run = subprocess.run([sys.executable, "-I", str(script), "set", str(src), str(out), "--boot-args=-v"],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    a, b = src.read_bytes(), out.read_bytes() if out.exists() else b""
    at = a.find(tool.TAG)
    diff = [i for i in range(min(len(a), len(b))) if a[i] != b[i]]
    check(run.returncode == 0 and len(a) == len(b) and diff
          and all(at + 16 <= i < at + tool.SLOT_SIZE for i in diff),
          "tool set: only the text area changes (%d bytes)" % len(diff))
    shown = subprocess.run([sys.executable, "-I", str(script), "show", str(out)], stdout=subprocess.PIPE).stdout.decode()
    check('accepted, boot-args "-v"' in shown, "tool show: %r" % shown.splitlines()[-1:])

    count = [0]

    def refused(name, image, value="-v", exists=False):
        count[0] += 1
        s = work / ("src-%d" % count[0])
        s.write_bytes(image)
        o = work / ("out-%d" % count[0])
        if exists:
            o.write_bytes(b"x")
        r = subprocess.run([sys.executable, "-I", str(script), "set", str(s), str(o), "--boot-args=" + value],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        untouched = (o.read_bytes() == b"x") if exists else not o.exists()
        check(r.returncode == 1 and untouched, "tool refuses %s: %s" % (name, r.stderr.decode().strip()))

    refused("a set slot", fake_elf(slot_text=b"boot-args=-s"))
    refused("two slots", fake_elf(slot_count=2))
    refused("no slot", fake_elf(slot_count=0))
    refused("not an ELF", b"MZ" + fake_elf()[2:])
    refused("an existing output", fake_elf(), exists=True)
    for value in ("", " -v", "-v ", "-v  -s", '"x"', "-v;x", "a" * 128, "-v\n", "ä", "-v\nboot-args=-s"):
        refused("value %r" % value, fake_elf(), value=value)


def test_firmware(elf, work):
    image = elf.read_bytes()
    try:
        at = tool.find_slot(image)
    except ValueError as error:
        check(False, "firmware: %s" % error)
        return
    check(tool.parse_slot(image[at:at + tool.SLOT_SIZE]) == (tool.EMPTY, ""),
          "firmware %s: one slot, at file offset 0x%x, empty" % (elf.name, at))
    copy = tool.set_boot_args(image, "-v osx360test=1")
    diff = [i for i in range(len(image)) if image[i] != copy[i]]
    check(diff and all(at + 16 <= i < at + tool.SLOT_SIZE for i in diff),
          "firmware: a copy with boot-args differs only in the text area (%d bytes)" % len(diff))


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("elf", nargs="?", type=Path)
    args = parser.parse_args()
    work = Path(tempfile.mkdtemp(prefix="xbox360-settings-"))
    try:
        exe = build(work)
        test_parse(exe)
        test_apply(exe)
        test_tool(work)
        if args.elf:
            test_firmware(args.elf, work)
    finally:
        shutil.rmtree(work)
    print("%d failures" % failures)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
