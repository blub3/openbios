# Low-load ELF: a firmware file that newer XeLL builds accept

State: 2026-12-04. Built and checked on the host only. Not yet started on a console.

## The fault

The firmware is linked for `0x07E00000` and its ELF asks to be loaded there. A
XeLL started from the console's flash (power on with the eject button) read
`kboot.conf`, tried the firmware file and printed:

    Elf is too large, abort! (size = 0x07EDD894)

The XeLL that the Aurora dashboard starts loads the same file. The two are
different builds. XeLL's ELF loader is `libxenon/drivers/elf/elf.c`, and it
changed twice:

| Loader | libxenon commits | How it places the image | Limit |
| --- | --- | --- | --- |
| sections | before `7bf0482` (read at `f7bbc68`) | copies each allocated section to its `sh_addr` | none |
| staged, 2020 | `7bf0482` up to `cddbd6d` | builds the image at `0x08000000 + p_paddr`, its copy of the file at `0x0B000000`, then copies the buffer to address 0 | file smaller than `0x03000000` bytes; an image that reaches `0x03000000` runs into the copy of the file |
| staged, 2026 | `cddbd6d` (October 2026) on | the same, with the copy of the file at `0x0DFE0000` | image must end below `0x05FE0000` |

The message with the end address of the image in it comes from the third
loader. The firmware ends at `0x07EDD894`, so it is refused.

## The fix

All three loaders jump to `e_entry` with the entry address in `r4`. The
firmware's entry code (`_entry` in `arch/ppc/xbox360/start.S`) has always
copied the image from the address in `r4` to its link address before running
anything else. So the firmware does not have to be loaded where it runs. Only
the addresses in the ELF headers have to change:

    python3 utils/xbox360-low-load.py obj-ppc/openbios-xbox360.elf openbios-xbox360-lowload.elf

The tool writes a copy with the entry point, the program header and the
allocated section headers moved to `0x02800000`. Code and data are the same
bytes. The firmware still runs at `0x07E00000`, with the same memory layout,
so nothing changes for BootX, for Mac OS X or for the drivers. A profile copy
of the firmware (one that names another mkext) is converted the same way.

`0x02800000` was chosen because the image then ends at `0x028DD894`: below
`0x03000000`, the lowest limit of the three loaders, and far above the start
of memory, where the oldest loader keeps its page table.

The load copy is needed only for the first moments: until the entry code has
copied the image and sent the waiting threads on (next section). After that it
is unused memory. BootX clears it: BootX-75 `main.c` runs
`bzero((char *)kImageAddr, kImageSize)`, which is `0x00004000`-`0x03FFFFFF`
(`sl.h`). The BootX version installed on the console was not read.

### The five waiting threads

XeLL sends hardware threads 1 to 5 to `e_entry + 0x60`, where the image has a
`b .`. With a low-load file that is the `b .` of the load copy at
`0x02800060`. `XenonPlatform` expects the threads at `0x07E00060`: it checks
that address, lowers the threads' priority there on every start, and starts
them from there with SMP on.

`start.S` therefore sends them on. After the image is complete at its link
address, and only if it was loaded somewhere else, the main thread writes a
four-instruction jump to `0x07E00060` behind the load copy's `b .` and then
turns that `b .` into a `nop`, each with the cache flushes of the entry code's
own copy routine. `XenonSMP.cpp` starts the threads with the same two steps in
the same order. Threads that are already spinning fall through; a thread that
arrives later runs straight through. A thread loses `r0` and `CTR`; XeLL's
`r3` (its number), `r4`, `r5` and MSR stay.

Loaded at its link address, the firmware skips this code. For a start through
the XeLL that Aurora starts, with the file as built, the only difference is
four more instructions: the comparison and the branch around the forward.

A firmware from before this change must not be converted. Its main thread
starts from a low-load file, but its five threads stay at `0x02800060`, in
memory that BootX clears a little later. A thread that fetches from there again
runs into zero words. The tool looks for the forward in the entry code and
refuses a firmware without it.

## Host check

    python3 tests/xbox360-xell-load-test.py obj-ppc/openbios-xbox360.elf

The test loads the firmware with a model of each of the three loaders, then
runs the firmware's real entry code in a small PowerPC interpreter, with six
threads and an instruction cache per thread that only `icbi` empties. It
checks:

- the firmware as built loads with the sections loader and is refused by the
  2026 loader with the message and number seen on the console;
- the low-load copy loads with all three loaders;
- after the entry code, the exception vectors are at address 0, the image at
  `0x07E00000` equals the loaded image, `.bss` is zero;
- what `XenonSMP.cpp` checks is true: a branch at `0x07E00000`, XeLL's
  argument block at `0x07E00008`, `b .` at `0x07E00060`, nothing in
  `0x07E00064`-`0x07E000FF`;
- all five waiting threads rest at `0x07E00060` with their state, whenever
  they arrive: before the main thread starts, during the copy, between the two
  writes of the forward, just after, and after the main thread has left the
  entry code;
- nothing writes into the loader's own code while threads may still be in it.

With `--old-firmware` the test looks at a firmware from before the thread
forward and reports where its threads stay.

## What is not known

- How a real XeLL differs from the models in detail. They were written from
  the source of four commits, not from a run. On the test console both XeLL
  builds loaded the low-load copy (see the test below).
- Whether all five waiting threads sit in the moved copy after a start
  through the XeLL in the flash. After a start through the XeLL from Aurora
  they do (six-processor check below). The one start through the flash XeLL
  made for this check stopped in the firmware before Mac OS X, cause unknown.
- Graphics acceleration after a start with the low-load copy. No GPU driver
  was loaded in the test.
- The test's cache model assumes that `icbi` on one thread reaches the other
  threads. The platform driver's thread start relies on the same and works on
  six threads.

## Test on the console (2026-12-05)

Xbox 360 Slim, Mac OS X 10.4.11, the build of branch
`claude/xell-low-load-native-hdmi` at commit `3df9144`, one processor. Each
start had its own `kboot.conf` entry and the same check sheet: SSH and the
desktop processes, the same seven platform drivers, the whole device tree
against a reference, memory size, the platform driver's lines about the
waiting threads, an 8 MiB Ethernet round trip and audio output.

| Start | File | Started by | Result |
| --- | --- | --- | --- |
| 1 | the firmware as built (loads at `0x07E00000`) | XeLL from Aurora | passed. The device tree equals the earlier firmware's; all 54 node handles and references are lower by 4 |
| 2 | the low-load copy (loads at `0x02800000`) | XeLL from Aurora | booted and passed every check but the device tree comparison as it was written: 30 lines differed from start 1. All were addresses and counters of Mac OS X's boot loader and kernel; every node handle was equal. Cause: see below |
| 3 | the low-load copy | XeLL in the flash (power on with the eject button) | passed. No dashboard appeared, Mac OS X booted, 0 failures on the sheet, and the device tree is byte for byte equal to start 1's |

So the same file boots Mac OS X from both XeLL builds, and Mac OS X starts
when the console was not started through the dashboard first.

**Why start 2's device tree differed.** Mac OS X's own driver cache
(`/System/Library/Extensions.mkext`) was out of date at that boot, because the
Extensions folder had been changed nine minutes before. BootX then loads the
drivers one by one, and its data and the kernel's objects land elsewhere
(`BootArgs` at `01565000` instead of `00a46000`, `BootXCacheHits` `0x6081`
instead of `0xc2`). A boot of the earlier firmware on the same day shows the
same values, and start 3, 19 minutes later with a current cache, shows start
1's. Compare device trees only between boots of the same kind.

For a start through the XeLL in the flash the default entry in `kboot.conf`
must name a low-load file. A restart from Mac OS X still comes up in the
dashboard.

### Six-processor check (2026-12-05, 22:55 to 23:18)

The same build as a low-load copy for the six-thread driver profile (the
tested low-load file with another archive name, 3 bytes differ). Every start
began with one processor; the sheet then started processors 1 to 5, read the
kernel's line for each, counted each processor's decrementer ticks, ran six
loops at once, held for two minutes and ran the health check.

| Start | File | Started by | Result |
| --- | --- | --- | --- |
| R | the earlier firmware as built | XeLL from Aurora | passed: six processors, 0 failures. The reference for the profile and the sheet |
| A | the low-load copy | XeLL from Aurora | passed: six processors, 0 failures; one "processor_start returned" line for each of processors 1 to 5, 722 to 2005 decrementer ticks in 5 s, six loops 3.53 s each, six processors still running after 120 s. Device tree equal to R's, all 54 handles lower by 4 |
| B | the low-load copy | XeLL in the flash (eject button) | **did not boot.** The firmware's screen ended with the last port of the last USB controller ("OHCI port 5 initial status=00000100"); the line "Mac OS X SSD autoboot v1" never came. The sheet was not run |

So after a start through Aurora's XeLL the five waiting threads are where the
platform driver starts them. For the flash XeLL the check is open: the same
code booted from it once (start 3) and stopped once (start B).

Between the last line on the screen and the missing one the firmware polls
the USB devices once more, clears 16 registers at `0xEA000010`, acknowledges
interrupts in a loop without a time limit, and finishes its start-up, all
without a message. Which step it was, and why, was found on 2026-12-06
with trace builds: the next section.

## The eject start's stop and its fix (2026-12-06)

### Cause

Found on the console with four trace builds (branches
`claude/xell-low-load-trace`, `-trace-ic`, `-trace-group`; the starts and
their numbers are in this file on `claude/xell-low-load-trace-group`,
section "Result on the console").

1. `setup_mmu` in `arch/ppc/xbox360/ofmem.c` cleared `HASH_SIZE` = 64 KiB at
   `0x08000000`. With a table size field of 0 in SDR1 the processor and
   `hash_page` use 256 KiB (`0x08000000`-`0x0803FFFF`).
2. After a start by the XeLL in the flash the 256 KiB arrive almost or
   wholly full of words with the valid bit (16069 to 16384 of 16384
   entries, four starts). After a start through Aurora it is about 4000.
3. `setup_mmu` writes the interrupt controller's page into the table once,
   by hand. Its group of eight entries lies in the part that was not
   cleared. With the group full, `hash_page` writes each new entry over
   another one. Two more pages go into the same group before the controller
   is first used (`0xEA001000`, the SMC's registers, and `0x1F00E000`,
   screen memory). On one start the second took the controller's slot.
4. The page fault that follows could not put the entry back: no translation
   list knows the page, and the controller's physical address
   (`0x0000020000050000`) does not fit `phys_addr_t`. The fault path mapped
   the page onto itself, physical `0xF0000000`, and the read never came
   back. A trace build stopped at this read, and a build that took the
   entry out on purpose stopped there too. It explains the stop after "OHCI
   port 5 initial status" (start B above), which was not traced itself.

Whether a start is hit depends on how many entries were written over before
the two later pages, and that on the leftovers. Of six eject starts of the
low-load firmware so far, two stopped (start B and a trace build), one was
hit and went on only because its build answered the fault, and three booted
without being hit (start 3 above and two trace builds).

An earlier text of this section said a leftover would have to look like a
valid entry for an address in use to do harm. That was wrong: a leftover
does harm by taking a slot.

### Fix (`claude/xell-low-load-fix`)

- `setup_mmu` clears the whole table, `HASH_TABLE_BYTES` = 256 KiB. The area
  lies inside the range the firmware claims for itself (up to
  `0x08100000`).
- `dsi_exception` knows the controller's page and writes its entry again.
  In this form it answered one fault on the console, and Mac OS X booted
  (trace build 4, start G1).

Either change is enough for the case seen. Both are in: the first removes
the cause, the second covers a group that fills up later by the firmware's
own entries.

The fix build keeps one thing from the trace builds, without screen output,
test code or a loop limit: the property `xbox360-trace` in `/chosen`, so a
start can be checked from Mac OS X:

```
ioreg -p IODeviceTree -w0 -n chosen | grep xbox360-trace
htab A B C D ack N FIRST LAST 0 ic S V S2 V2 faults F evict E grp W page:slot... over P
```

| Field | Meaning |
| --- | --- |
| `htab A B C D` | the table area on arrival, before the clear: entries with the valid bit in the first 64 KiB, of those the ones shaped like this firmware's own, and the same two for the other 192 KiB |
| `ack N FIRST LAST 0` | vectors read by the interrupt loop, the first and the last |
| `ic S V S2 V2` | the controller's slot after `setup_mmu` and the valid entries of its group before; the slot before the interrupt loop (-1: gone) and the valid entries then |
| `faults F` | page faults on the controller's page that were answered |
| `evict E` | entries `hash_page` wrote over another one, up to the interrupt loop |
| `grp W page:slot...` | writes into the controller's group, the first eight as page:slot |
| `over P` | the page whose entry was written over the controller's, or `none` |

Expected with the fix on every start, whatever `htab` reports: `ic 0 0 0
V2` (the controller's entry is the first in an empty group and still
there before the loop), `faults 0`, `over none`. In the one trace start
where the group was empty on arrival (through Aurora), `grp` read
`3 f0000:0 ea001:1 1f00e:2`.

### Host check of the fix (commit `b0d742c`)

Built on the owner's PC in the workflow's image (`powerpc-linux-gnu-gcc`
12.2.0):

- no compiler warning in `arch/ppc/xbox360`;
- disassembly: `memset(0x08000000, 0, 0x40000)` in `setup_mmu`;
  `dsi_exception` calls `hash_page(dar, 0x0000020000050000, 0x6a)` for page
  `0xF0000000`;
- against a build of the tested source (`b39068a`) made the same way: of
  110 object files, 107 are byte-identical, `init.o` and `ofmem.o` differ,
  `kernel.o` differs in one byte (the minute of the build time). Functions
  whose size changed: `arch_of_init`, `dsi_exception`, `hash_page`,
  `setup_mmu`; new: `xbox360_trace_ic_slot`;
- the four host tests pass (`ehci-transfer`, `usb-keyboard-init`,
  `ehci-handoff`, `xbox360-xell-load`);
- the low-load copy loads at `0x02800000`; set back to `0x07E00000` it
  equals the file as built.

### Test on the console (2026-12-06, 08:57 to 09:34)

Xbox 360 Slim, Mac OS X 10.4.11, the `gpudev` profile's drivers (mkext
`XGDV.MKE`), one processor, cache boots. The criteria were written before
the first start; criteria and record are in
`osx360/session-baseline/2026-12-06-eject-fix/`.

| Start | Route | `xbox360-trace` | Result |
| --- | --- | --- | --- |
| F1 | eject button | `htab 4092 0 12270 0 ack 3 74 14 0 ic 0 0 0 3 faults 0 evict 0 grp 3 f0000:0 ea001:1 1f00e:2 over none` | booted, desktop; check sheet 0 failures |
| F2 | eject button | `htab 4089 0 12268 0`, the rest as F1 | booted, desktop |
| F3 | eject button, after 30 s without mains power | `htab 4072 0 12218 0`, the rest as F1 | booted, desktop |
| F4 | eject button | `htab 4084 0 12253 0`, the rest as F1 | booted, desktop |
| A1 | XeLL from Aurora | `htab 446 0 3635 0 ack 4 78 14 0`, the rest as F1 | booted, desktop; check sheet 0 failures |

- On each eject start the upper 192 KiB arrived full (12218 to 12270 of
  12288 entries with the valid bit), the condition under which the stop
  occurred. After the clear the controller's group was empty (`ic 0 0`),
  its entry went to slot 0 and was there before the interrupt loop, no
  entry was written over another one (`evict 0`), no fault.
- `vm_page_bootstrap: 64697 free pages` on all five, the profile's number
  for a cache boot. Health check passed on F1 and A1 (SSH, WindowServer,
  Finder, Dock, an 8 MiB Ethernet round trip, audio).
- The area arrives full even after thirty seconds without mains power
  (F3): the leftovers are written during the start itself.
- Against the device tree of a boot of the earlier firmware: the property
  `xbox360-trace` is new, the 54 handles are lower by 4 (the build date's
  text is one character shorter), and 13 kernel objects lie 128 bytes lower
  ("Power Management private data" in `ioreg`), which goes with the extra
  property. Nothing else in 1515 lines.

Not shown by this test: the fault path's repair in this build (it did not
run; the same lines answered one fault in trace build 4), other driver
profiles, six processors.

One switch-on between F2 and F3 went to the Aurora dashboard and never
reached XeLL; cause not known, not the firmware's.

### Not changed

`hash_page` looks for an existing entry of the same page before it takes a
new slot, but the compare never matches (it compares `avpn` with the stored
`avpn >> 7`), so a page that is mapped again gets a second entry. The
firmware has worked with this so far, and a change there reaches every
mapping; it is left for a change of its own. That change is on
`claude/hash-page-compare`: `Documentation/xbox360/hash-page-compare.md`.
