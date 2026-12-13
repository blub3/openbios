#!/usr/bin/env python3
"""Host checks for mac-boot's search for BootX (branch firmware/onedisk).

Compiles arch/ppc/xbox360/macboot.c from MACBOOT-SEARCH-BEGIN to
MACBOOT-SEARCH-END against a model of the Forth stack, the /aliases node and
open-dev, seek, read and close-dev on USB disk paths, the way pc-parts and
mac-parts answer them (packages/pc-parts.c: partitions count from 0 and no
number means entry 0; packages/mac-parts.c: no number picks the system
partition, 0 is the whole disk without a file). Then checks the Forth side
of mac-boot (arch/ppc/xbox360/xbox360.fs) by its text: with a ud1 alias it
evaluates the same boot line as before this branch.
No hardware claim. Run: python3 tests/mac-boot-search-test.py
"""
from pathlib import Path
import re
import subprocess
import tempfile

root = Path(__file__).resolve().parents[1]
CC = ['cc', '-std=gnu11', '-Wall', '-Wextra', '-Wno-unused-parameter',
      '-Wno-unused-function', '-fsanitize=address,undefined',
      '-fno-sanitize-recover=all', '-g']


def cut(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


src = (root / 'arch/ppc/xbox360/macboot.c').read_text()
search = cut(src, '/* MACBOOT-SEARCH-BEGIN', '/* MACBOOT-SEARCH-END */')

pre = r'''
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
typedef uintptr_t ucell;
typedef int phandle_t;

static ucell stack[64];
static int sp;
static void PUSH(ucell v) { assert(sp < 64); stack[sp++] = v; }
static ucell POP(void) { assert(sp > 0); return stack[--sp]; }
static ucell pointer2cell(const void *p) { return (ucell)p; }
static void push_str(const char *s) { PUSH(pointer2cell(s)); PUSH(strlen(s)); }

static char log_text[16384];
static int printk(const char *fmt, ...)
{
    char line[512];
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(line, sizeof(line), fmt, ap);
    va_end(ap);
    strcat(log_text, line);
    return 0;
}

/* The model: aliases, and the paths that open with what they hold. */
#define BOOTX "\\System\\Library\\CoreServices\\BootX"
static const char *aliases[20];
struct file { const char *path; const unsigned char *data; int len; int seek_fails; };
static struct file files[32];
static int nfiles, opens, closes, open_now, max_open;
static char opened_paths[256][128];

static const unsigned char chrp[] = "<CHRP-BOOT>\n<COMPATIBLE>\nMacRISC";
static const unsigned char chrp_lower[] = "<chrp-boot>\n<compatible>";
static const unsigned char xcoff[] = { 0x01, 0xdf, 0x00, 0x04 };
static const unsigned char apm_block0[] = { 'E', 'R', 0x02, 0x00, 0, 0, 0, 0 };
static const unsigned char text[] = "hello, not a boot file";

static void model(void)
{
    memset(aliases, 0, sizeof(aliases));
    memset(files, 0, sizeof(files));
    nfiles = opens = closes = open_now = max_open = 0;
    sp = 0;
    log_text[0] = 0;
}
static void file(const char *path, const unsigned char *data, int len)
{
    files[nfiles].path = path; files[nfiles].data = data; files[nfiles].len = len;
    nfiles++;
}

static phandle_t find_dev(const char *path)
{
    return strcmp(path, "/aliases") ? 0 : 7;
}
static const char *get_property(phandle_t ph, const char *name, int *len)
{
    assert(ph == 7 && len == NULL);
    for (int i = 0; i < 20 && aliases[i]; i++)
        if (!strcmp(aliases[i], name))
            return "/pci@d0000000/pci-bridge@0/usb@4,1/disk@1";
    return NULL;
}

static void fword(const char *word)
{
    if (!strcmp(word, "open-dev")) {
        int len = POP();
        const char *s = (const char *)POP();
        char path[128];
        assert(len < (int)sizeof(path));
        memcpy(path, s, len); path[len] = 0;
        strcpy(opened_paths[opens++ % 256], path);
        for (int i = 0; i < nfiles; i++)
            if (!strcmp(files[i].path, path)) {
                open_now++;
                if (open_now > max_open) max_open = open_now;
                PUSH(1000 + i);
                return;
            }
        PUSH(0);
    } else if (!strcmp(word, "$call-method")) {
        int ih = POP();
        int mlen = POP();
        const char *m = (const char *)POP();
        struct file *f = &files[ih - 1000];
        assert(ih >= 1000 && ih < 1000 + nfiles);
        if (mlen == 4 && !memcmp(m, "seek", 4)) {
            int hi = POP(), lo = POP();
            assert(hi == 0 && lo == 0);
            PUSH(f->seek_fails ? (ucell)-1 : 0);
        } else if (mlen == 4 && !memcmp(m, "read", 4)) {
            int n = POP();
            unsigned char *buf = (unsigned char *)POP();
            int k = n < f->len ? n : f->len;
            memcpy(buf, f->data, k);
            PUSH(k);
        } else {
            assert(!"method");
        }
    } else if (!strcmp(word, "close-dev")) {
        int ih = POP();
        assert(ih >= 1000);
        closes++; open_now--;
    } else {
        assert(!"word");
    }
}

static int count(const char *s)
{
    int n = 0;
    for (const char *p = log_text; (p = strstr(p, s)); p++) n++;
    return n;
}
'''

main = r'''
#define CHECK(x) do { if (!(x)) { fputs(log_text, stderr); \
    fprintf(stderr, "line %d: %s\n", __LINE__, #x); exit(1); } } while (0)

/* Runs xbox360-find-bootx; returns the boot line or NULL. */
static const char *find(void)
{
    macboot_find();
    CHECK(sp >= 1);
    if (!POP()) { CHECK(sp == 0 && open_now == 0); return NULL; }
    CHECK(sp == 2);
    int len = POP();
    const char *s = (const char *)POP();
    static char line[128];
    memcpy(line, s, len); line[len] = 0;
    CHECK(open_now == 0);                     /* every opened path closed */
    return line;
}
static int ud1(void)
{
    macboot_ud1();
    CHECK(sp == 1);
    return POP() != 0;
}

int main(void)
{
    const char *line;

    /* S1: one USB disk alone with an MBR: FAT32 in entry 0 (XeLL's files),
     * HFS+ in entry 1 (pc-parts' partition 1). No ud1: the search runs and
     * finds BootX at ud0:1 after ud0:, and ud0:0 (both the FAT partition). */
    model(); aliases[0] = "ud"; aliases[1] = "ud0";
    file("ud0:1," BOOTX, chrp, sizeof(chrp));
    CHECK(!ud1());
    line = find();
    CHECK(line && !strcmp(line, "boot ud0:1," BOOTX));
    CHECK(opens == 3 && closes == 1 && max_open == 1);
    CHECK(!strcmp(opened_paths[0], "ud0:," BOOTX) && !strcmp(opened_paths[1], "ud0:0," BOOTX));
    CHECK(count("mac-boot: BootX at ud0:1," BOOTX "\n") == 1);
    puts("S1: one MBR disk alone: boot ud0:1, after 3 opens");

    /* S2: today's start: the stick (ud0, FAT only) and the Tiger SSD with an
     * Apple map (ud1; mac-parts picks the HFS+ partition for "ud1:,").
     * xbox360-ud1? is true: mac-boot evaluates the boot line of before.
     * Were the search asked, it would name the same path. */
    model(); aliases[0] = "ud"; aliases[1] = "ud0"; aliases[2] = "ud1";
    file("ud1:," BOOTX, chrp, sizeof(chrp));
    file("ud1:3," BOOTX, chrp, sizeof(chrp));
    file("ud1:0," BOOTX, apm_block0, sizeof(apm_block0));
    CHECK(ud1() && opens == 0);
    line = find();
    CHECK(line && !strcmp(line, "boot ud1:," BOOTX));
    puts("S2: stick + Apple-map SSD: ud1? true (no disk opened); search agrees: ud1:,");

    /* S3: the stick and a one-disk MBR disk as ud1: "ud1:," is entry 0 (FAT)
     * and the boot of before returns; the search then finds ud1:1. */
    model(); aliases[0] = "ud"; aliases[1] = "ud0"; aliases[2] = "ud1";
    file("ud1:1," BOOTX, chrp, sizeof(chrp));
    CHECK(ud1());
    line = find();
    CHECK(line && !strcmp(line, "boot ud1:1," BOOTX) && opens == 11 + 3);
    puts("S3: stick + MBR disk: ud1:1, after ud0's 11 paths");

    /* S4: one Apple-map disk alone: "ud0:," (mac-parts' own choice). */
    model(); aliases[0] = "ud"; aliases[1] = "ud0";
    file("ud0:," BOOTX, chrp, sizeof(chrp));
    line = find();
    CHECK(line && !strcmp(line, "boot ud0:," BOOTX) && opens == 1);
    puts("S4: one Apple-map disk alone: ud0:,");

    /* S5: mac-parts' partition 0 opens the whole disk without a file: its
     * first bytes ("ER") are turned down, and partition 3 is taken. */
    model(); aliases[0] = "ud"; aliases[1] = "ud0";
    file("ud0:0," BOOTX, apm_block0, sizeof(apm_block0));
    file("ud0:3," BOOTX, chrp, sizeof(chrp));
    line = find();
    CHECK(line && !strcmp(line, "boot ud0:3," BOOTX) && opens == 5 && closes == 2);
    puts("S5: whole-disk open turned down by the signature; ud0:3,");

    /* S6: the signatures: lower case and XCOFF 0x01DF taken; text not. */
    {
        unsigned char tiny[] = { 0x01 };
        CHECK(macboot_bootx_signature(chrp, sizeof(chrp)));
        CHECK(macboot_bootx_signature(chrp_lower, sizeof(chrp_lower)));
        CHECK(macboot_bootx_signature(xcoff, sizeof(xcoff)));
        CHECK(!macboot_bootx_signature(text, sizeof(text)));
        CHECK(!macboot_bootx_signature(apm_block0, sizeof(apm_block0)));
        CHECK(!macboot_bootx_signature(chrp, 9));
        CHECK(!macboot_bootx_signature(tiny, 1));
    }
    model(); aliases[0] = "ud"; aliases[1] = "ud0";
    file("ud0:," BOOTX, text, sizeof(text));
    file("ud0:2," BOOTX, xcoff, sizeof(xcoff));
    line = find();
    CHECK(line && !strcmp(line, "boot ud0:2," BOOTX));
    puts("S6: <CHRP-BOOT> in either case and XCOFF 0x01DF taken; other files not");

    /* S7: no BootX anywhere (two disks): false, every path opened once,
     * every opened file closed. */
    model(); aliases[0] = "ud"; aliases[1] = "ud0"; aliases[2] = "ud1";
    file("ud0:0,FAT", text, sizeof(text));
    file("ud1:0," BOOTX, apm_block0, sizeof(apm_block0));
    CHECK(find() == NULL && opens == 22 && closes == 1);
    CHECK(count("mac-boot: no USB disk holds " BOOTX "\n") == 1);
    puts("S7: no BootX: false after 22 paths, all closed");

    /* S8: a stale ud0 (a disk detached during the wait: nothing opens) and
     * the disk again as ud1; the aliases end at the first one missing. */
    model(); aliases[0] = "ud"; aliases[1] = "ud0"; aliases[2] = "ud1";
    aliases[3] = "ud3";                       /* after a gap: not looked at */
    file("ud3:," BOOTX, chrp, sizeof(chrp));
    CHECK(find() == NULL && opens == 22);
    file("ud1:1," BOOTX, chrp, sizeof(chrp));
    opens = closes = 0;
    line = find();
    CHECK(line && !strcmp(line, "boot ud1:1," BOOTX));
    puts("S8: stale alias skipped; the search stops at the first missing alias");

    /* S9: a seek that fails: not taken, and the file is closed. */
    model(); aliases[0] = "ud"; aliases[1] = "ud0";
    file("ud0:," BOOTX, chrp, sizeof(chrp));
    files[0].seek_fails = 1;
    file("ud0:1," BOOTX, chrp, sizeof(chrp));
    line = find();
    CHECK(line && !strcmp(line, "boot ud0:1," BOOTX) && closes == 2);
    puts("S9: failed seek: not taken, closed");

    /* S10: sixteen disks at most, eleven paths each. */
    model();
    static char names[17][8];
    aliases[0] = "ud";
    for (int i = 0; i < 17; i++) { snprintf(names[i], 8, "ud%d", i); aliases[i + 1] = names[i]; }
    file("ud16:1," BOOTX, chrp, sizeof(chrp));    /* past the limit */
    CHECK(find() == NULL && opens == 16 * 11);
    puts("S10: seventeen disks: the first sixteen looked at, 11 paths each");
    puts("mac-boot search tests passed");
    return 0;
}
'''

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    (path / 'm.c').write_text(pre + search + main)
    subprocess.run(CC + [str(path / 'm.c'), '-o', str(path / 'm')], check=True)
    subprocess.run([str(path / 'm')], check=True)

# ------------------------------------------------- the Forth side, by text
fs = (root / 'arch/ppc/xbox360/xbox360.fs').read_text()
before = ('  0 state-valid !\n  0 !load-size\n'
          '  s" boot ud1:,\\System\\Library\\CoreServices\\BootX" evaluate\n')
ud1_word = cut(fs, ': mac-boot-ud1\n', ';\n')
assert ud1_word == ': mac-boot-ud1\n' + before, ud1_word
mac_boot = cut(fs, ': mac-boot\n', '\n;\n')
body = [l.strip() for l in mac_boot.splitlines()[1:] if not l.strip().startswith('\\')]
assert body == [
    's" xenon-hdmi-audio" evaluate',
    's" xbox360-ud1?" evaluate if',
    'mac-boot-ud1',
    '." mac-boot: ud1 did not boot; looking for BootX on every USB disk" cr',
    'then',
    's" xbox360-find-bootx" evaluate if',
    '0 state-valid !',
    '0 !load-size',
    'evaluate',
    'then',
], body
# The words the Forth evaluates by name are the ones macboot.c binds.
binds = re.findall(r'bind_func\("([^"]+)"', src)
assert binds == ['xbox360-ud1?', 'xbox360-find-bootx'], binds
init = (root / 'arch/ppc/xbox360/init.c').read_text()
assert 'xbox360_macboot_init();' in init
build = (root / 'arch/ppc/build.xml').read_text()
assert '<object source="xbox360/macboot.c"' in build
print('F1: mac-boot-ud1 holds the boot line of before, word for word; '
      'mac-boot runs it first when xbox360-ud1? is true')
print('mac-boot Forth text checks passed')
