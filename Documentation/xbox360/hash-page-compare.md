# `hash_page`'s compare for an existing entry

State: 2026-12-06. Branch `claude/hash-page-compare`, cut from
`codex/usb2-ssd-boot` at `bcbf8fd`. Built and checked on the host. **Not yet
started on a console.**

Marks: **[read]** in the source named; **[host]** measured on the host with
the function cut from the source (`tests/xbox360-hash-page-test.py`);
**[console]** measured on the console, record named; **[guess]** neither.

## The defect

`hash_page` (`arch/ppc/xbox360/ofmem.c`; line numbers of `bcbf8fd`) writes a
page's translation into its group of eight entries. Before it takes a free
slot it looks for an entry of the same page, to write over it ("replace old
translation"). That compare never matches [read]:

- line 328 computes `avpn = (vsid << 12) | ((pgidx >> 4) & 0x0F80)`: the
  abbreviated page number already shifted into place, low 7 bits zero;
- line 376 stores `avpn >> 7` into the 25-bit field `avpn` of `mPTE_64_t`
  (`arch/ppc/xbox360/mmutypes.h`);
- line 338 compares that field with `avpn` itself, unshifted. For this
  firmware's pages the field holds `0x8000` to `0x81FF` and `avpn` is
  `0x400000` to `0x40FF80`, so no entry the firmware wrote can match.

The machine code says the same [read, disassembly of a build of `bcbf8fd` in
the workflow's image]: the loop loads the entry's second word, shifts it
right by 7 (`srwi r8,r8,7`) and compares it with the unshifted value
(`cmplw cr7,r8,r29`). The compare does not look at the valid bit or the
hash-function bit either.

The line is upstream's: it came with `hash_page_64` of the QEMU target
(`189c907`, 2009, `arch/ppc/qemu/ofmem.c`) and was copied with the xbox360
target (`8a3d5cf`). The same file compares correctly in the code written for
the trace on 2026-12-06: `xbox360_trace_ic_slot` (line 471) and the trace
lines in `hash_page` (line 364) compare the field with `avpn >> 7`.

## What it does in a boot

**Who calls `hash_page`** [read]: `setup_mmu` once (the interrupt
controller's page), `dsi_exception` and `isi_exception` on every data and
instruction storage fault. Nothing else: `ofmem_arch_map_pages` and
`ofmem_arch_unmap_pages` are empty (`ofmem.c`, lines 115 to 125), so the
generic `claim`, `map` and `unmap` (`libopenbios/ofmem_common.c`, lines
715, 773, 818, 859) never write or clear an entry. The two fault handlers do
not read DSISR or SRR1: every storage fault is treated as a missing entry.

**When the compare would matter.** A fault for a missing entry means the
processor found no valid entry of the page in its groups [guess: the
architecture's rule, not read for this note], and then there is nothing to
find. The compare only decides something when `hash_page` runs for a page
whose entry is still in its group:

1. a storage fault for another reason than a missing entry: for example an
   instruction fetch from a page written guarded (mode `0x6a`, the I/O
   pages) [guess for the processor's behaviour; the bits are read in
   `hash_page`];
2. the controller's page faulting while its entry is there (the fault
   path's repair in `dsi_exception` then calls `hash_page`);
3. a retried access that faults again because the new entry is not yet
   visible to the processor's table search: `hash_page` stores the entry
   and runs `tlbie` without a `sync` [guess];
4. any future code that writes entries for pages that may be mapped, such as
   a real `ofmem_arch_map_pages`.

In those cases, on `bcbf8fd` [host]:

| Scenario (test name) | `bcbf8fd` | With the fix |
| --- | --- | --- |
| a page mapped three times, the third time to another frame (`remap`) | three entries: slots 0 and 1 still point to the old frame, slot 2 to the new | one entry, slot 0, the new frame |
| a full group, one of its pages mapped nine more times (`full-group`) | nine evictions; afterwards eight copies of that page and none of the other seven pages | nothing written over; all eight pages in their slots |
| the controller's entry in place, a fault on its page (`ic-present`) | a second entry of the controller in slot 1 | the entry written again in slot 0 |

So one page can take its whole group, one entry per call, and then writes
over its own copies in the rotation of `next_evicted_slot`. A fault that
repeats for a reason other than a missing entry (case 1) does not end with
either code, because the access is retried; with `bcbf8fd` the loop also
empties the group of every other page [guess, from the code].

**What the console showed so far** [console,
`osx360/session-baseline/2026-12-06-eject-fix/RESULTS.md`]: on five starts
of the fix build, up to the interrupt loop, `evict 0`, `faults 0` and in
the controller's group `grp 3 f0000:0 ea001:1 1f00e:2`: three writes for
three pages, each into a slot of its own. Nothing shows a page mapped twice
there. The other 2047 groups are not counted, and nothing is counted after
the interrupt loop, so BootX's faults are not seen at all.

**When evictions start** [read, from the hash]: the table has 2048 groups of
eight (256 KiB, SDR1 size field 0). The group is `(VSID ^ page index) &
0x7FF`; inside one 256 MiB segment, pages 8 MiB apart share a group. With
the fix a page holds at most one entry, so a group writes over an entry only
when a ninth different page of it is touched. With `bcbf8fd` a page faulting
while present (cases 1 to 3) also fills its group.

**What Mac OS X finds** [read]: the firmware tells Mac OS X about its
mappings with the MMU node's `translations` property, which is built from
ofmem's list of translations (`ofmem_common.c`, lines 233 to 277), not from
the table. A second entry of a page never reaches that property. The table
itself (`0x08000000` to `0x0803FFFF`) lies in the memory the firmware
claims for itself (`ofmem_init`, up to `0x08100000`) and is the one the
processor searches while BootX runs with the firmware's translation on.
When Mac OS X's kernel stops using it was not read (there is no XNU source
in the project).

**A separate finding, not changed here** [read]: because
`ofmem_arch_unmap_pages` is empty, an `unmap` leaves the page's entry in the
table, and a `map` of an address that already has an entry changes nothing
in the table: no fault comes, since the old entry is still found. A program
that remaps a virtual page it has already touched keeps the old frame until
the entry is pushed out of its group. Whether BootX does that was not read.

## The fix (`13d3121`)

One line of the compare, and one count:

- `hash_page` matches an entry when it is valid, written with the primary
  hash, has `avpn_low` 0 and has `avpn == avpn >> 7`: exactly what the
  function writes for that page. The group and the abbreviated page number
  together name one page, so another page cannot match.
- `xbox360_trace_found` counts the matches. The property `xbox360-trace`
  gets one more field at its end, `found N`, taken with `evict` before the
  interrupt loop. The property grows by 8 bytes (102 to 110 bytes on an
  eject start of the fix build's kind, 100 to 108 through Aurora).

What the fix does not change for the interrupt controller [host]: its entry
from `setup_mmu` goes into slot 0 of an empty group; the SMC's page and the
screen page take slots 1 and 2 (`ic-group`, the same numbers as on the
console); when a ninth page of the group takes the controller's slot, the
fault path writes the entry back into the next slot of the rotation
(`fault-repair`). Both scenarios give the same numbers on `bcbf8fd` and on
the fix. The one difference for the controller is case 2 above
(`ic-present`), which never ran on the console (`faults 0`).

Not changed: the order in which an entry that is written over is stored
(two doublewords, valid bit with the first) and the missing `sync` after
the store; the handlers still do not read why a fault came.

## Host check (commit `13d3121`)

- `python3 -I tests/xbox360-hash-page-test.py`: `hash_page` and
  `xbox360_trace_ic_slot` cut from `ofmem.c` and compiled for the host with
  a mock 256 KiB table, only the `tlbie` line replaced by a counter;
  `-Wall -Wextra -Werror`, address and undefined-behaviour sanitizers. Six
  scenarios: `ic-group`, `remap`, `full-group`, `fault-repair`,
  `ic-present`, `compare-fields` (an entry with the page's number but
  without the valid bit, with the secondary-hash bit or with a nonzero
  upper word is not the page's). All pass. With the source of `bcbf8fd`
  (`python3 -I tests/xbox360-hash-page-test.py OLD-ofmem.c`): `remap`,
  `full-group` and `ic-present` fail. The workflow runs the test.
- Built in the workflow's image (`ghcr.io/openbios/openbios-builder:master`,
  digest `bf806644ccff`) on the owner's PC, with `bcbf8fd` built the same
  way beside it: one warning in each build (the linker's "LOAD segment with
  RWX permissions"); of 110 object files only `init.o` and `ofmem.o`
  differ. Function sizes: `hash_page` 520 to 572 bytes, `arch_of_init` 3884
  to 3896; every other function the same. The disassembly of the fix
  compares the entry's low two bits with 1 (valid, primary hash), its first
  word with 0, and the field with the value shifted right by 7.
- The local build of `bcbf8fd` against the tested firmware of `b0d742c`
  (`osx360/firmware-builds/fix-b0d742c-local`): 8 bytes differ, all of them
  the build date (`compare-firmware-builds.py`).
- The other host tests pass (`ehci-transfer`, `usb-keyboard-init`,
  `ehci-handoff`, `xbox360-xell-load` on the built file).
- The low-load copy loads at `0x02800000` to `0x028DD8E4`; set back to
  `0x07E00000` it equals the file as built. The copy for the `gpudev`
  drivers, `GDVHPC.ELF` (archive name `XGDV.MKE`), differs from it in the
  14 bytes of the name. Checksums: `osx360/firmware-builds/hashpage-13d3121-local/README.md`.

## Console test

Not run. The criteria, written before any start:
`osx360/session-baseline/2026-12-06-hash-page/criteria.md`.
