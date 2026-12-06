#!/usr/bin/env python3
"""Run hash_page and xbox360_trace_ic_slot of arch/ppc/xbox360/ofmem.c on the
host, against a mock page table of 256 KiB (SDR1 size field 0: 2048 groups of
eight 16-byte entries).

The two functions are cut out of the source as they are; only the one tlbie
line is replaced by a host stub that counts it. Each scenario runs in a
process of its own, because next_evicted_slot keeps its rotation in a static.
No hardware claim: the group a page lands in is checked against the hash the
code computes, and the entry's fields against what the code writes.

Run: python3 -I tests/xbox360-hash-page-test.py [path/to/ofmem.c]
With a path, the functions are taken from that file instead (for example the
source before a change), and the scenarios that fail are named.
"""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(__file__).resolve().parents[1]
ofmem_path = Path(sys.argv[1]) if len(sys.argv) > 1 else root / 'arch/ppc/xbox360/ofmem.c'
ofmem = ofmem_path.read_text()


def cut(text, start, end):
    a = text.index(start)
    return text[a:text.index(end, a)]


hash_src = cut(ofmem, '/* Return the next slot to evict', 'void\ndsi_exception')
tlbie = 'asm volatile("tlbie %0" :: "r"(ea));'
assert hash_src.count(tlbie) == 1, 'the tlbie line in hash_page changed'
hash_src = hash_src.replace(tlbie, 'host_tlbie(ea);')
slot_src = cut(ofmem, 'int\nxbox360_trace_ic_slot', 'void\nsetup_mmu')
segr_base = re.search(r'#define\s+SEGR_BASE\s+(0x[0-9A-Fa-f]+)', ofmem).group(1)

mmu = (root / 'arch/ppc/xbox360/mmutypes.h').read_text()
pte = mmu[mmu.index('typedef struct mPTE_64 {'):mmu.index('} mPTE_64_t;') + len('} mPTE_64_t;')]
header = (root / 'arch/ppc/xbox360/xbox360.h').read_text()
ic_defs = '\n'.join(line for line in header.splitlines()
                    if re.match(r'#define\s+XBOX360_IC_(PHYS|VIRT)\b', line))
assert ic_defs.count('#define') == 2

preamble = r'''
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
typedef unsigned long ucell;
#define PAGE_SHIFT 12
#define SEGR_BASE ''' + segr_base + '\n' + ic_defs + '\n' + pte + r'''
_Static_assert(sizeof(mPTE_64_t) == 16, "a page table entry is 16 bytes");

#define TABLE_BYTES 0x40000UL
static mPTE_64_t *table;
static uint64_t mfsdr1(void) { return (uint64_t)(uintptr_t)table; }
static unsigned long tlbies;
static void host_tlbie(unsigned long ea) { (void)ea; tlbies++; }

unsigned int xbox360_trace_evictions;
unsigned int xbox360_trace_found;
unsigned int xbox360_trace_group_writes;
unsigned int xbox360_trace_group_log[8];
unsigned int xbox360_trace_ic_overwriter;
'''

test = r'''
static int failures;
#define CHECK(cond) do { if (!(cond)) { failures++; \
    printf("  failed, line %d: %s\n", __LINE__, #cond); } } while (0)

/* The group and the stored AVPN of a page, computed here, the way the
 * processor's primary hash does it for this table. */
static unsigned group_of(unsigned long ea)
{
    uint64_t vsid = (ea >> 28) + SEGR_BASE, pgidx = (ea & 0x0FFFFFFF) >> 12;
    return (unsigned)((vsid ^ pgidx) & 0x7FF);
}
static uint32_t avpn_of(unsigned long ea)
{
    uint64_t vsid = (ea >> 28) + SEGR_BASE, pgidx = (ea & 0x0FFFFFFF) >> 12;
    return (uint32_t)((vsid << 5) | (pgidx >> 11));
}
static mPTE_64_t *group(unsigned long ea) { return table + group_of(ea) * 8; }
static int is_entry_of(const mPTE_64_t *p, unsigned long ea)
{
    return p->v && !p->h && p->avpn_low == 0 && p->avpn == avpn_of(ea);
}
/* Entries of the page in its group, and the slot of the first. */
static int entries_of(unsigned long ea, int *slot)
{
    int n = 0;
    *slot = -1;
    for (int i = 0; i < 8; i++)
        if (is_entry_of(&group(ea)[i], ea)) {
            if (*slot < 0)
                *slot = i;
            n++;
        }
    return n;
}
static int valid_in(unsigned long ea)
{
    int n = 0;
    for (int i = 0; i < 8; i++)
        n += group(ea)[i].v;
    return n;
}
static void summary(const char *name)
{
    printf("%s: evict %u found %u grp %u tlbie %lu\n", name, xbox360_trace_evictions,
           xbox360_trace_found, xbox360_trace_group_writes, tlbies);
}

#define IC XBOX360_IC_VIRT
#define SMC 0xEA001000UL
#define SCREEN 0x1F00E000UL
#define CODE 0x07E10000UL
/* Pages 8 MiB apart in one segment fall into the same group. */
#define SAME_GROUP(ea, k) ((ea) + (unsigned long)(k) * 0x800000UL)

/* The interrupt controller's group as on the console (2026-12-06, F1 to A1):
 * setup_mmu's entry, then the SMC's page, then a page of screen memory. */
static void ic_group(void)
{
    int valid, slot;

    CHECK(group_of(IC) == 0x40F && group_of(SMC) == 0x40F && group_of(SCREEN) == 0x40F);
    hash_page(IC, XBOX360_IC_PHYS, 0x6a);
    CHECK(xbox360_trace_ic_slot(&valid) == 0 && valid == 1);
    hash_page(SMC, SMC, 0x6a);
    hash_page(SCREEN, SCREEN, 0x02);
    CHECK(xbox360_trace_ic_slot(&valid) == 0 && valid == 3);
    CHECK(entries_of(SMC, &slot) == 1 && slot == 1);
    CHECK(entries_of(SCREEN, &slot) == 1 && slot == 2);
    CHECK(xbox360_trace_group_writes == 3);
    CHECK(xbox360_trace_group_log[0] == ((IC >> 12) << 4 | 0));
    CHECK(xbox360_trace_group_log[1] == ((SMC >> 12) << 4 | 1));
    CHECK(xbox360_trace_group_log[2] == ((SCREEN >> 12) << 4 | 2));
    CHECK(xbox360_trace_ic_overwriter == 0);
    CHECK(xbox360_trace_evictions == 0 && xbox360_trace_found == 0 && tlbies == 3);

    const mPTE_64_t *e = &group(IC)[0];
    CHECK(e->rpn == (XBOX360_IC_PHYS >> 12) && e->pp == 2);
    CHECK(e->w && e->i && !e->m && e->g && !e->r && !e->c && !e->n && !e->sw);
    e = &group(SCREEN)[2];
    CHECK(e->rpn == (SCREEN >> 12) && e->pp == 2 && !e->w && !e->i && !e->g);
    summary("ic-group");
}

/* A page that is mapped again keeps one entry; a new address replaces the
 * old one in the same slot. */
static void remap(void)
{
    int slot;

    hash_page(CODE, CODE, 0x02);
    hash_page(CODE, CODE, 0x02);
    CHECK(entries_of(CODE, &slot) == 1 && slot == 0);
    CHECK(valid_in(CODE) == 1);
    hash_page(CODE, 0x00100000, 0x02);
    CHECK(entries_of(CODE, &slot) == 1 && slot == 0);
    CHECK(group(CODE)[0].rpn == 0x100);
    CHECK(xbox360_trace_found == 2 && xbox360_trace_evictions == 0 && tlbies == 3);
    summary("remap");
}

/* A full group: mapping one of its pages again writes over nothing. Then
 * nine more mappings of that page, as a fault that repeats would make. */
static void full_group(void)
{
    int slot;

    for (int k = 0; k < 8; k++)
        hash_page(SAME_GROUP(0x00610000UL, k), SAME_GROUP(0x00610000UL, k), 0x02);
    CHECK(valid_in(0x00610000UL) == 8 && xbox360_trace_evictions == 0);
    for (int n = 0; n < 9; n++)
        hash_page(SAME_GROUP(0x00610000UL, 3), SAME_GROUP(0x00610000UL, 3), 0x02);
    for (int k = 0; k < 8; k++)
        CHECK(entries_of(SAME_GROUP(0x00610000UL, k), &slot) == 1 && slot == k);
    CHECK(xbox360_trace_evictions == 0 && xbox360_trace_found == 9);
    summary("full-group");
}

/* The fault path's repair (dsi_exception on the controller's page), the way
 * the tested build does it: a ninth page of the group takes the controller's
 * slot, the repair writes the entry back into the next slot of the rotation. */
static void fault_repair(void)
{
    int valid;

    hash_page(IC, XBOX360_IC_PHYS, 0x6a);
    hash_page(SMC, SMC, 0x6a);
    hash_page(SCREEN, SCREEN, 0x02);
    for (int k = 1; k <= 5; k++)
        hash_page(SAME_GROUP(IC, k), SAME_GROUP(IC, k), 0x6a);
    CHECK(valid_in(IC) == 8 && xbox360_trace_evictions == 0);
    hash_page(SAME_GROUP(IC, 6), SAME_GROUP(IC, 6), 0x6a);
    CHECK(xbox360_trace_evictions == 1);
    CHECK(xbox360_trace_ic_slot(&valid) == -1 && valid == 8);
    CHECK(xbox360_trace_ic_overwriter == (SAME_GROUP(IC, 6) >> 12) + 1);
    hash_page(IC, XBOX360_IC_PHYS, 0x6a);              /* as dsi_exception */
    CHECK(xbox360_trace_ic_slot(&valid) == 1 && valid == 8);
    CHECK(xbox360_trace_evictions == 2 && xbox360_trace_found == 0);
    CHECK(xbox360_trace_group_writes == 10);
    summary("fault-repair");
}

/* A fault on the controller's page while its entry is there (a fault that
 * is not a missing entry): the entry is written again in its own slot. */
static void ic_present(void)
{
    int valid;

    hash_page(IC, XBOX360_IC_PHYS, 0x6a);
    hash_page(IC, XBOX360_IC_PHYS, 0x6a);              /* as dsi_exception */
    CHECK(xbox360_trace_ic_slot(&valid) == 0 && valid == 1);
    CHECK(xbox360_trace_found == 1 && xbox360_trace_evictions == 0);
    CHECK(xbox360_trace_ic_overwriter == 0);
    summary("ic-present");
}

/* What counts as the page's entry: valid, primary hash, the whole AVPN.
 * Slot 0: the page's AVPN with the secondary-hash bit; slot 1: another page;
 * slot 2: the page's AVPN with a nonzero upper word; slots 3 and 4: free;
 * slot 5: the page's AVPN without the valid bit. None is the page's entry,
 * so the page goes into the first free slot, 3, and slot 5 stays as it is. */
static void compare_fields(void)
{
    mPTE_64_t *g = group(CODE);
    int slot;

    g[0].avpn = avpn_of(CODE); g[0].h = 1; g[0].v = 1;
    g[1].avpn = avpn_of(SAME_GROUP(CODE, 1)); g[1].v = 1;
    g[2].avpn = avpn_of(CODE); g[2].avpn_low = 1; g[2].v = 1;
    g[5].avpn = avpn_of(CODE); g[5].rpn = 0x12345;
    hash_page(CODE, CODE, 0x02);
    CHECK(entries_of(CODE, &slot) == 1 && slot == 3);
    CHECK(!g[5].v && g[5].rpn == 0x12345);
    CHECK(g[0].h && g[2].avpn_low == 1 && g[1].avpn == avpn_of(SAME_GROUP(CODE, 1)));
    CHECK(xbox360_trace_found == 0 && xbox360_trace_evictions == 0);
    summary("compare-fields");
}

int main(int argc, char **argv)
{
    static const struct { const char *name; void (*run)(void); } scenarios[] = {
        { "ic-group", ic_group }, { "remap", remap }, { "full-group", full_group },
        { "fault-repair", fault_repair }, { "ic-present", ic_present },
        { "compare-fields", compare_fields },
    };

    table = aligned_alloc(TABLE_BYTES, TABLE_BYTES);
    if (!table)
        return 2;
    memset(table, 0, TABLE_BYTES);
    for (unsigned s = 0; s < sizeof(scenarios) / sizeof(scenarios[0]); s++)
        if (argc == 2 && !strcmp(argv[1], scenarios[s].name)) {
            scenarios[s].run();
            free(table);
            return failures != 0;
        }
    if (argc == 2 && !strcmp(argv[1], "list")) {
        for (unsigned s = 0; s < sizeof(scenarios) / sizeof(scenarios[0]); s++)
            puts(scenarios[s].name);
        free(table);
        return 0;
    }
    free(table);
    return 2;
}
'''

with tempfile.TemporaryDirectory() as tmp:
    path = Path(tmp)
    (path / 'test.c').write_text(preamble + slot_src + hash_src + test)
    subprocess.run(['cc', '-std=c11', '-Wall', '-Wextra', '-Werror',
                    '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-g',
                    str(path / 'test.c'), '-o', str(path / 'test')], check=True)
    names = subprocess.run([str(path / 'test'), 'list'], check=True,
                           capture_output=True, text=True).stdout.split()
    failed = []
    for name in names:
        result = subprocess.run([str(path / 'test'), name], capture_output=True, text=True)
        sys.stdout.write(result.stdout + result.stderr)
        if result.returncode != 0:
            failed.append(name)
    if failed:
        print('hash_page tests FAILED: ' + ', '.join(failed))
        sys.exit(1)
    print('hash_page tests passed: the controller\'s group as on the console, a page mapped '
          'again keeps one entry, a full group loses nothing, the fault path\'s repair '
          'unchanged, the fields of the compare')
