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

- Which loader the XeLL that Aurora starts has. The firmware as built loads
  there today, which fits the sections loader. The low-load copy passes the
  model of that loader, but only a start on the console shows it.
- How a real XeLL differs from the models. They were written from the source
  of four commits, not from a run.
- Whether Mac OS X starts at all when the console was not started through the
  dashboard first. Every result so far was measured after Aurora.
- The test's cache model assumes that `icbi` on one thread reaches the other
  threads. The platform driver's thread start relies on the same and works on
  six threads.

## Test on the console (not done)

Each step with its own `kboot.conf` entry and the usual checks, in this order,
so that a failure points at one change:

1. the new firmware as built, started from Aurora's XeLL: nothing may differ;
2. the low-load copy, started from Aurora's XeLL;
3. the low-load copy, started from the XeLL in the flash.

For step 3 the default entry in `kboot.conf` must name a low-load file. A
restart from Mac OS X still comes up in the dashboard.

## Seen on the way, not changed

`setup_mmu` in `arch/ppc/xbox360/ofmem.c` clears `HASH_SIZE` = 64 KiB at
`0x08000000`, but with a table size field of 0 in SDR1 the processor and
`hash_page` use 256 KiB (`0x08000000`-`0x0803FFFF`). The other 192 KiB hold
what the loader left there: a copy of the firmware file with the sections
loader, the start of the staging buffer with the newer ones. A leftover word
would have to look like a valid entry for an address in use to do harm, and
starts through the sections loader have worked with this for months. It is
recorded here because the leftover contents differ between loaders.
