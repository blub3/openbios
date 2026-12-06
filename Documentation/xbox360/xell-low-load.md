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
without a message. Which step it was is not known. Branch
`claude/xell-low-load-trace` adds a line after each step.

## Seen on the way, not changed

`setup_mmu` in `arch/ppc/xbox360/ofmem.c` clears `HASH_SIZE` = 64 KiB at
`0x08000000`, but with a table size field of 0 in SDR1 the processor and
`hash_page` use 256 KiB (`0x08000000`-`0x0803FFFF`). The other 192 KiB hold
what the loader left there: a copy of the firmware file with the sections
loader, the start of the staging buffer with the newer ones. A leftover word
would have to look like a valid entry for an address in use to do harm, and
starts through the sections loader have worked with this for months. It is
recorded here because the leftover contents differ between loaders.

## Trace build (this branch only, not for the stick's default)

Made on 2026-12-06 to find where start B stopped. It changes one thing in
behaviour: the interrupt loop gives up after 1,000,000 reads and goes on. All
else is messages, each starting with "Trace:".

| Line | Where | What it tells |
| --- | --- | --- |
| `page table area on arrival ... N (M) in the 64K that are cleared, N (M) in the 192K that are not` | under the banner | what lay in the 256 KiB the processor uses as its page table before `setup_mmu` cleared the first 64 KiB: entries with the valid bit, and in brackets those shaped like this firmware's own. A number in the last bracket means entries of an earlier run are still in use as page table |
| `USB poll <controller>/<device> ... done` | after each OHCI controller's start | each device is named before its poll. A poll that never returns is the last name on the screen |
| `USB startup done` | after the last controller | |
| `registers at ea000010 cleared` | | |
| `interrupt ack read N vectors, first X, last Y` | | what the loop read. `STILL PENDING, going on`: the loop would not have ended |
| `firmware start-up done` | end of `arch_of_init` | the next line on the screen is the autoboot message |
| `DSI loop` / `ISI loop: 100000 faults in a row at A` | any time | one page faulting without end: the processor does not use the entry the firmware wrote |

Read the last "Trace:" line on the screen: the stop lies after it and before
the line that should follow.

A start that boots leaves the numbers in the device tree, property
`xbox360-trace` of `/chosen`: `htab` with the four page table counts in the
order of the screen's line, then `ack` with the reads, the first and the last
vector, and 1 if a vector was still pending. From Mac OS X:
`ioreg -p IODeviceTree -w0 -n chosen | grep xbox360-trace`.

## Trace build 3 (`claude/xell-low-load-trace-ic`)

Made on 2026-12-06 after the trace build stopped on an eject start with
`registers at ea000010 cleared` as its last line: the stop lies at the first
read of the interrupt controller, or in the print after it.

What the source says about that read. It is a suspect, not yet shown on the
console:

- `setup_mmu` writes the controller's page (virtual `0xF0000000`, physical
  `0x200_0005_0000`) into the page table once, with `hash_page`. No
  translation list knows the page.
- `hash_page` puts it into group `0x40F` of the table (byte offset
  `0x20780`). That lies in the 192 KiB `setup_mmu` does not clear.
- When all eight entries of a group have the valid bit, `hash_page`
  overwrites one of them. A counter chooses which, and every such overwrite,
  in any group, moves the counter on. On the eject start of 2026-12-06 all
  16384 entries of the area had the valid bit on arrival; through Aurora it
  was 3990. With a full group, a later entry for another page of the same
  group can overwrite the controller's.
- The controller is first used in the interrupt loop. If its entry is gone,
  the page fault path finds no translation and maps the page onto itself,
  that is onto physical `0xF0000000`. What a read there does on this machine
  is not known.

The build adds to the trace build, and clears 64 KiB as before:

| Line | What it tells |
| --- | --- |
| `interrupt controller page in the page table` or `GONE from the page table`, then `slot A at setup (B of 8 valid before), slot C now (D valid), E evictions` | just before the loop: A, the slot `setup_mmu`'s entry went to; B, how many entries of its group had the valid bit before; C, the slot now, -1 if gone; D, valid entries now; E, how often `hash_page` has overwritten an entry |
| `faults on the interrupt controller page, answered with its address: N` | after the loop. The page fault path now knows the page and counts its faults. N above 0 with `GONE` before: the entry was missing at the read, and the start went on because the fault was answered |

The property `xbox360-trace` gets `ic A B C D faults N evict E` behind the
earlier numbers.

- `GONE`, faults above 0, and the start goes on: the suspect is shown.
- `in the page table`, and the start stops with no further line: the suspect
  is wrong; the read hangs for another reason.

## Trace build 4 (`claude/xell-low-load-trace-group`)

Made on 2026-12-06 after two eject starts with trace build 3 that booted with
the controller's entry still in place (`ic 5 8 5 8 faults 0`, 1788 and 1778
evictions). Build 3 cannot refute the suspect by not showing it: its own
trace code may move the entry to a slot that is not hit.

Two additions:

| Line | What it tells |
| --- | --- |
| `writes into its group: W, page:slot ...; controller's entry overwritten by page: P` | before the loop: every write `hash_page` made into the controller's group (the first eight as page number and slot; `f0000` is the controller's own page), and the page whose entry was written over the controller's, or `none`. W of 1 means no other page ever goes there |
| `FORCED TEST ...`, `entry taken out; reading the controller now. If no line follows, a missing entry gives the stop` | only when fewer than 8192 of the 16384 entries of the page table area had the valid bit on arrival (through Aurora: 3990; by the eject button: 16371, 16384). The controller's entry is taken out on purpose and the page fault path is left as before the trace builds |
| `FORCED TEST went on: N reads, first X, last Y; ...` | the read came back. The entry is put back, the loop runs again, the start goes on |

**A start through Aurora with this build is expected to stop if the suspect is
right. Do not make it the stick's default outside that test.** After the stop:
start by the eject button, which does not run the forced test.

The property `xbox360-trace` gets `grp W page:slot ... over P force F U N X Y Z`
behind the earlier numbers: F 1 if the forced test ran, U faults left
unanswered, then what the forced loop read.

Built on the owner's PC in the builder image of the workflow
(`ghcr.io/openbios/openbios-builder:master`, the digest the workflow's log
names). Control: commit `e211887` rebuilt there equals the workflow's file in
all but the six bytes of the build time.

## Result on the console (2026-12-06, 06:44 to 08:33): why the eject start stopped

Xbox 360 Slim, Mac OS X 10.4.11, `smp6c` profile. Eleven starts; the record
is `osx360/session-baseline/2026-12-06-eject-stop/RESULTS.md`.

| Start | Build | Route | Result | `xbox360-trace`, or the photo's lines |
| --- | --- | --- | --- | --- |
| T0, T0b | trace (`c2f83a7`) | Aurora | booted | `htab 413 0 3577 0 ack 4 78 14 0`, twice the same |
| T1 | trace (`c2f83a7`) | eject | **stopped**, last line `registers at ea000010 cleared` | page table area `4096 (0)`, `12288 (0)` |
| K1 | trace 3 (`e211887`) | eject | booted | `htab 4096 0 12288 0 ack 3 74 14 0 ic 5 8 5 8 faults 0 evict 1788` |
| K2 | trace 3 (`e211887`) | eject | booted | `htab 4094 0 12277 0 ack 3 74 14 0 ic 5 8 5 8 faults 0 evict 1778` |
| F1 | trace 4 (`130ddf5`) | Aurora, forced test | **stopped**, last line `entry taken out; reading the controller now` | `419 (0)`, `3619 (0)`; `slot 0 at setup (0 of 8 valid before), slot 0 now (3 valid), 42 evictions`; `writes into its group: 3, page:slot f0000:0 ea001:1 1f00e:2` |
| G1 | trace 4 (`130ddf5`) | eject | booted | `htab 4019 0 12050 0 ack 3 74 14 0 ic 5 8 -1 8 faults 1 evict 1576 grp 3 f0000:5 ea001:4 1f00e:5 over 1f00e force 0 0 0 7c 7c 0` |

What this shows, link by link:

1. After a start by the XeLL in the flash the 256 KiB the processor searches
   as page table arrive almost or wholly full of leftovers with the valid bit
   (16069 to 16384 of 16384 entries). After a start through Aurora it is
   about 4000. `setup_mmu` clears the first 64 KiB only.
2. The interrupt controller's page is written into group `0x40F`, in the
   part that is not cleared. With the group full (8 of 8) the entry goes in
   by overwriting another, and so does every later entry: 1576 to 1788
   overwrites before the interrupt loop.
3. Two more pages are written into the same group before the controller is
   first used: `0xEA001000` (the SMC's registers) and `0x1F00E000` (screen
   memory). Through Aurora they take free slots (F1: 0, 1, 2).
4. In G1 the screen page took slot 5, the controller's slot (`over 1f00e`).
   The entry was gone before the loop (`-1`).
5. With the entry gone and the page fault path as it was, the first read of
   the controller never comes back (F1, forced; T1 and the start of
   2026-12-05 23:14 by themselves). The fault path knows no translation for
   the page and maps it onto itself, physical `0xF0000000`.
6. Answering that fault with the controller's address lets the start go on
   (G1: `faults 1`, then 3 vectors read, Mac OS X booted).

Whether it happens on a given start depends on the count of overwrites
before the two later writes, and that on how many free slots the leftovers
have. K1 and K2 were not hit.

Six processors after an eject start: run once, on K1 (trace build 3), check
sheet with 0 failures.

Not a fix: these are trace builds, and build 4 stops on purpose through
Aurora. The fix is to be a build of its own: the page fault path knows the
controller's page, and `setup_mmu` clears the whole table.

Seen besides, not the firmware's stop: after each of the three eject starts
that booted (K1, K2, G1) the `smp6c` profile showed no picture; the graphics
driver's ring stood at `rptr=0x410 wptr=0x412`. `xbox360-inherited-scanout`
reads the same after eject and Aurora starts.
