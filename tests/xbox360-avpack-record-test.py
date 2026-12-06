#!/usr/bin/env python3
"""Host test of the AV pack record (arch/ppc/xbox360/init.c).

When the scanout XeLL hands over is not the tested 720p, the firmware asks
the system controller once for the AV pack (command 0x0f, read only) and
records it in /chosen as xbox360-avpack, with the multi-out connector (bits
2 to 4) and the HDMI hot-plug line (bit 6, 0 when a screen is there), as
libxenon decodes it (drivers/xenon_smc/xenon_smc.h).

The test cuts the mailbox code and the record out of init.c as they are,
compiles them for the host against a simulated mailbox (send status 0x84,
send data 0x80, receive status 0x94, receive data 0x90), and checks the
message sent, the reply taken, the waits and the property. It also checks
in the source that the record runs only on the probe's "not the tested
720p" answer, and only after cpu_xenon_init.

    python3 tests/xbox360-avpack-record-test.py
"""
import os
import re
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SOURCE = os.path.join(ROOT, "arch", "ppc", "xbox360", "init.c")

HEAD = r"""
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef int phandle_t;
#define XBOX360_SMC_BASE ((uintptr_t)0xEA001000u)

/* The simulated mailbox. */
static int send_free_after;          /* polls of 0x84 before it reads free; -1: never */
static int send_polls, sent_open, sent_words, messages_sent;
static unsigned char sent[16];
static unsigned char replies[8][16];
static int reply_count, reply_pos, reply_word;
static int reply_delay, recv_polls;  /* polls of 0x94 after sending before replies show */
static unsigned int waited_ms;
static int have_chosen = 1;
static char prop_name[64], prop_value[128];
static int prop_len = -1;

static uintptr_t reg(volatile unsigned int *a) { return (uintptr_t)a - XBOX360_SMC_BASE; }

static unsigned int in_le32(volatile unsigned int *a)
{
    switch (reg(a)) {
    case 0x84:
        send_polls++;
        return (send_free_after >= 0 && send_polls > send_free_after) ? 4 : 0;
    case 0x94:
        if (!messages_sent)
            return 0;
        recv_polls++;
        return (recv_polls > reply_delay && reply_pos < reply_count) ? 4 : 0;
    }
    abort();
}

static void out_le32(volatile unsigned int *a, unsigned int v)
{
    switch (reg(a)) {
    case 0x84:
        if (v == 4) { sent_open = 1; sent_words = 0; }
        else if (v == 0) { if (sent_open && sent_words == 4) messages_sent++; sent_open = 0; }
        return;
    case 0x94:
        if (v == 4) reply_word = 0;
        else if (v == 0) reply_pos++;
        return;
    }
    abort();
}

/* The console's accessors are big-endian; copying the bytes keeps the
 * message in memory order on any host, which is what they do there. */
static void out_be32(volatile unsigned int *a, unsigned int v)
{
    if (reg(a) != 0x80 || !sent_open || sent_words >= 4)
        abort();
    memcpy(sent + 4 * sent_words++, &v, 4);
}

static unsigned int in_be32(volatile unsigned int *a)
{
    unsigned int v;
    if (reg(a) != 0x90 || reply_pos >= reply_count || reply_word >= 4)
        abort();
    memcpy(&v, replies[reply_pos] + 4 * reply_word++, 4);
    return v;
}

static void mdelay(unsigned int ms) { waited_ms += ms; }
static phandle_t find_dev(const char *path) { return strcmp(path, "/chosen") == 0 && have_chosen; }
static void set_property(phandle_t ph, const char *name, const char *buf, int len)
{
    (void)ph;
    snprintf(prop_name, sizeof(prop_name), "%s", name);
    memcpy(prop_value, buf, len < 128 ? len : 128);
    prop_len = len;
}
#define printk(...) fprintf(stderr, __VA_ARGS__)
"""

TAIL = r"""
static int hexbyte(const char *s) { unsigned int b; sscanf(s, "%2x", &b); return (int)b; }

/* argv: send_free_after reply_delay have_chosen reply... (32 hex digits each) */
int main(int argc, char **argv)
{
    send_free_after = atoi(argv[1]);
    reply_delay = atoi(argv[2]);
    have_chosen = atoi(argv[3]);
    for (int i = 4; i < argc && reply_count < 8; i++, reply_count++)
        for (int j = 0; j < 16; j++)
            replies[reply_count][j] = (unsigned char)hexbyte(argv[i] + 2 * j);
    xbox360_record_avpack();
    printf("prop=%s|name=%s|len=%d|sent=", prop_len >= 0 ? prop_value : "-", prop_name, prop_len);
    for (int j = 0; j < 16; j++)
        printf("%02x", sent[j]);
    printf("|messages=%d|taken=%d|waited=%u\n", messages_sent, reply_pos, waited_ms);
    (void)xbox360_scanout_untested;
    return 0;
}
"""


def cut(text, pattern, what):
    m = re.search(pattern, text, re.S | re.M)
    if not m:
        raise SystemExit("init.c: %s not found" % what)
    return m.group(0)


def build(tmp):
    text = open(SOURCE, encoding="ascii").read()
    parts = [
        cut(text, r"^typedef union \{\n.*?\} xbox360_smc_msg;\n", "xbox360_smc_msg"),
        cut(text, r"^static void\nxbox360_smc_write_ready\(xbox360_smc_msg \*msg\)\n\{\n.*?^\}\n", "xbox360_smc_write_ready"),
        cut(text, r"^static int\nxbox360_smc_query\(xbox360_smc_msg \*msg\)\n\{\n.*?^\}\n", "xbox360_smc_query"),
        cut(text, r"^static const char xbox360_scanout_untested\[\] =\n.*?;\n", "xbox360_scanout_untested"),
        cut(text, r"^static void __attribute__\(\(noinline\)\)\nxbox360_record_avpack\(void\)\n\{\n.*?^\}\n", "xbox360_record_avpack"),
    ]
    # unsigned long is 32 bits on the console (PowerPC, 32-bit firmware).
    parts[0] = parts[0].replace("unsigned long   data32[4];", "uint32_t data32[4];")
    if "uint32_t data32[4];" not in parts[0]:
        raise SystemExit("init.c: xbox360_smc_msg changed; adjust the test")
    src = os.path.join(tmp, "avpack.c")
    exe = os.path.join(tmp, "avpack")
    with open(src, "w") as f:
        f.write(HEAD + "\n".join(parts) + TAIL)
    subprocess.run(["cc", "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-funsigned-char",
                    "-fsanitize=address,undefined", "-o", exe, src], check=True)
    return exe


def message(*data):
    b = bytes(data) + bytes(16 - len(data))
    return b.hex()


def expected(avpack):
    return "avpack %02x: multi-out %u, HDMI hot plug %s (bit 6 = %u)" % (
        avpack, (avpack >> 2) & 7, "no" if avpack & 0x40 else "yes", (avpack >> 6) & 1)


NO_REPLY = "avpack: no reply from the system controller"
QUERY = message(0x0F)

# (what, send_free_after, reply_delay, have_chosen, replies, property, messages, taken, waited)
CASES = [
    ("a screen there (bit 6 = 0)", 0, 0, 1, [message(0x0F, 0x1F)], expected(0x1F), 1, 1, 0),
    ("no screen (bit 6 = 1)", 0, 0, 1, [message(0x0F, 0x5F)], expected(0x5F), 1, 1, 0),
    ("an older HDMI value, 0x13", 0, 0, 1, [message(0x0F, 0x13)], expected(0x13), 1, 1, 0),
    ("the mailbox busy for 3 ms first", 3, 0, 1, [message(0x0F, 0x1F)], expected(0x1F), 1, 1, 3),
    ("the reply after 5 ms", 0, 5, 1, [message(0x0F, 0x5F)], expected(0x5F), 1, 1, 5),
    ("a power message first, dropped (one message a millisecond)", 0, 0, 1, [message(0x83, 0x11), message(0x0F, 0x5F)], expected(0x5F), 1, 2, 1),
    ("a late I2C reply first, dropped", 0, 0, 1, [message(0x11, 0x00, 0x00, 0x2C), message(0x0F, 0x1F)], expected(0x1F), 1, 2, 1),
    ("no reply: gives up after 100 ms", 0, 0, 1, [], NO_REPLY, 1, 0, 100),
    ("only other messages: gives up", 0, 0, 1, [message(0x83, 0x60), message(0x83, 0x62)], NO_REPLY, 1, 2, 100),
    ("the mailbox never free: nothing sent", -1, 0, 1, [], NO_REPLY, 0, 0, 100),
    ("no /chosen: no property, no fault", 0, 0, 0, [message(0x0F, 0x1F)], None, 1, 1, 0),
]


def source_checks():
    text = open(SOURCE, encoding="ascii").read()
    checks = []
    lit = "skipped: inherited scanout is not the tested 720p mode"
    checks.append(("the probe's answer is written once, in xbox360_scanout_untested", text.count(lit) == 1))
    probe = cut(text, r"^static const char \*xbox360_try_1080p\(void\)\n\{\n.*?^\}\n", "xbox360_try_1080p")
    checks.append(("the probe returns it for a scanout that is not the tested 720p",
                   re.search(r"\(xbox360_gpu_read\(0x6528\) & 1\)\)\n\s+return xbox360_scanout_untested;", probe) is not None))
    checks.append(("it is the probe's only use of it", probe.count("xbox360_scanout_untested") == 1))
    body = text[text.index("\narch_of_init(void)"):]
    m = re.search(r"if \(mode_test == xbox360_scanout_untested\)\n\s+xbox360_record_avpack\(\);", body)
    checks.append(("arch_of_init records only on that answer", m is not None))
    checks.append(("and after cpu_xenon_init", m is not None and body.index("cpu_xenon_init();") < m.start()))
    checks.append(("the record is called nowhere else", text.count("xbox360_record_avpack();") == 1))
    checks.append(("the query is used only by the record", text.count("xbox360_smc_query(&") == 1))
    return checks


def main():
    failures = 0
    for what, ok in source_checks():
        print("%s %s" % ("ok  " if ok else "FAIL", what))
        failures += not ok
    with tempfile.TemporaryDirectory() as tmp:
        exe = build(tmp)
        for what, free, delay, chosen, replies, prop, msgs, taken, waited in CASES:
            out = subprocess.run([exe, str(free), str(delay), str(chosen)] + replies,
                                 capture_output=True, text=True, check=True).stdout.strip()
            f = dict(kv.split("=", 1) for kv in out.split("|"))
            want_prop = "-" if prop is None else prop
            ok = (f["prop"] == want_prop and
                  (prop is None or (f["name"] == "xbox360-avpack" and int(f["len"]) == len(prop) + 1)) and
                  (msgs == 0 or f["sent"] == QUERY) and
                  int(f["messages"]) == msgs and int(f["taken"]) == taken and int(f["waited"]) == waited)
            print("%s %s: %s" % ("ok  " if ok else "FAIL", what, out))
            failures += not ok
    if failures:
        print("FAIL: %d" % failures)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
