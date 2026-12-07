# Quiet start (FW-13, a test build)

Branch `firmware/quiet-start`, from the base `bcbf8fd` (the code of the
stick's default `RFSEN.ELF`, which is `RFSH1.ELF` with the archive name
`XRSN.MKE`). Not tested on the console. Not for the default.

## What it changes

The firmware's own lines (every `printk`: "OpenBIOS 1.1 [date]", "Memory",
"Patching BootX", the mkext search, …) go through one routine,
`xbox360_putchar` (`arch/ppc/xbox360/console.c`), which draws them into the
framebuffer. In this build that routine keeps the text in memory (the last
8192 characters) and draws nothing. The screen is still cleared to black
once, at the first line, as before, so no leftover memory shows.

`xbox360_console_show()` draws the kept text and turns drawing on for
good. It is called:

- by `panic()` and `fatal_error()` (`xbox360.c`), before their own line:
  every stop the firmware itself detects ends in its whole log on the
  screen;
- when BootX is put into its verbose start (`macosx/bootx.c`,
  `bootx_check_verbose_bootargs()`), so a verbose start shows the firmware's
  lines too.

Not changed: the display node's terminal (`drivers/xenos.fs`, `fb8-install`),
which BootX uses for its picture and for its own text; the Forth prompt,
should a boot end there, also writes through it. **A boot that hangs
without a panic shows a black screen**; to see where it stopped, start the
default firmware, which draws every line.

Which start shows text: on this base nothing can set `boot-args`, so the
setting is the menu entry (the quiet file or the default). With the boot
settings slot (`claude/boot-settings`) a `-v` in `boot-args` would show it.

## Checks on the PC (2026-12-07)

- Host test `tests/xbox360-quiet-start-test.py` (in the workflow): the calls
  in `panic`, `fatal_error` and BootX's verbose branch; `console.c` compiled
  for the host against a simulated framebuffer: a quiet run sets no pixel
  and clears every one; `show()` then gives exactly the framebuffer of a run
  that draws from the start; past 8192 characters it gives that of the last
  8192; a second `show()` changes nothing; later lines are drawn. 14 checks,
  0 failures. A planted fault (`quiet = 0` at start) is caught.
- Built in the workflow's image with the build minute pinned to
  `RFSH1.ELF`'s: against the base's build, `console.o`, `xbox360.o`,
  `bootx.o` and `libxbox360.a` differ; `init.o` and `ofmem.o` differ only in
  debug data (their `.text`, `.rodata`, `.data`, `.sdata`, `.bss` are equal:
  the three lines added to `xbox360.h` move line numbers). `.text` +292
  bytes, `.data` +4, `.bss` +8200 (the kept text); `.rodata` the same size.
  The low-load copy loads at `0x02800000`-`0x028DF8CC` and runs at
  `0x07E00000`; the XeLL load test passes (both loaders, four other arrival
  orders). One compiler warning, the linker's usual "RWX" one.
- The workflow's build on `58d33c6` equals the PC's build made with the
  workflow's minute (release ELF and its low-load copy, sha256 from the
  run's log).

## Console criteria (written before any start)

One eject start of the quiet file with the default's archive (`XRSN.MKE`),
the owner watching:

| # | What | Passes when |
| --- | --- | --- |
| Q1 | Mac OS X up | SSH within 5 minutes |
| Q2 | No firmware text | the owner: after XeLL's own screen, black until BootX's picture (or, if BootX draws none today, until the desktop); no line such as "OpenBIOS 1.1 [Dec 6 2026 07:44]", "Memory", "Patching BootX" |
| Q3 | BootX and Tiger as before | the owner: what follows is what the default shows (recorded) |
| Q4 | The firmware's numbers | `xbox360-trace` as the default's: `ack 3 74 14 0`, `htab` third number 10000 or more, `ic 0 0 0 3 faults 0 evict 0 grp 3 f0000:0 ea001:1 1f00e:2 over none`; any difference named |
| Q5 | Profile and kind of boot | the quiet entry is the default; `vm_page_bootstrap` 64,679 free pages with the driver cache (the firmware's claimed range is unchanged) |
| Q6 | The check sheet | 0 failures, HEALTH PASS |

A failed start on the console (text shown by `panic`) is not part of this
run: it would need a file that fails on purpose.

Q5's number was first written as 64684, which is the number of `rfsh1`. The
quiet file loads `rfsen`'s archive `XRSN.MKE`, and a cache boot of `rfsen`
gives 64,679. The lead pointed this out at 12:15, before the run, and the
number above is corrected to match.

## Console run (2026-12-07)

- **The start:** one eject start of the entry `rsnq1`, on the owner's go at
  17:13 ("Yes continue"), with the owner watching. The lead ran it as queue
  34, step 10 of that day's AltiVec sitting.
  - The file was `RSNQ1.ELF` (MD5 `126f85c3…`) with `XRSN.MKE`, the stick's
    `kboot.conf` `d4977307…` with `default=rsnq1`.
  - Shutdown command at 17:14:17; booted 17:16:23; a cache boot.
- The records are in the project's `session-baseline/2026-12-07-altivec-sitting/`
  folder: `rsnq1-start.txt`, `rsnq1-start.wait.txt`, `rsnq1-start.dmesg.txt`
  and `health-rsnq1.txt`.

| # | Result | Pass |
| --- | --- | --- |
| Q1 | SSH answered at 17:16:59, 2 min 42 s after the shutdown command (the press of eject was not timed) | yes |
| Q2 | The owner, 17:24: "It was black and than usual, for a very brief moment it was yellow and than it got correct again and the loading icon appeared". Black after XeLL's own text; no firmware line named | yes |
| Q3 | As usual, with one open point: a very brief yellow picture after BootX's picture, before the loading icon (below) | open |
| Q4 | `htab 3766 0 11343 0 ack 3 74 14 0 ic 0 0 0 3 faults 0 evict 0 grp 3 f0000:0 ea001:1 1f00e:2 over none`; the default `rfsen` on the boot before it (15:21:09): `htab 3921 0 11802 0`, the rest the same | yes |
| Q5 | `default=rsnq1`; `vm_page_bootstrap: 64679 free pages`; driver cache used (`BootXCacheHits` 0xc2) | yes |
| Q6 | HEALTH PASS at 17:17:49 (SSH, WindowServer, Finder, Dock, an Ethernet transfer of 8 MiB, audio) | yes |

- **Other readings:**
  - The interrupt controller's phandle is `07e69a18` (`07e69a14` on the
    default). It is an address in the firmware's memory, and a different
    build places it differently.
  - One processor ran; the default's seven drivers were loaded; there was no
    `panic.log`.
- **The yellow moment** was read from the source (not measured) on
  2026-12-07 at 17:31; the full reading is in the project's
  `coordination/notes/lead.md`. The owner's photo is private and stays out of
  the repository.
  - **Handed on, the same in both files:** this firmware passes on the same
    display values as the default, and BootX copies them into the kernel's
    `Video`:
    - the scanout at `0x1F000000` (`init.c` 462), which the display node
      reads back as `address`;
    - depth 32 and `linebytes` = width × 4.
  - **BootX's picture is correct:** BootX draws it through the firmware's
    tiled `fill-rectangle` and `draw-rectangle`, because its own linear
    words are renamed by `macosx/bootx.c`.
  - **The cause is after the handover:** `XenonPE` writes the picture linear
    into the buffer that is still being shown, before it switches the scanout
    (the gpu thread's reading, `osx360-drivers` `98719a6`).
  - **What differs between the files:** only the picture at handover. The
    default has the quiesce lines over BootX's picture, or a black screen if
    its console wrapped.
  - **So by this reading the default shows the same moment.** Whether it does
    is not yet seen on the console.
- **Not shown by this run:** a failed start, in which `panic` draws the kept
  text.
- After the run the stick's default went back to `rfsen` at 17:17:56;
  `RSNQ1.ELF` stays on the stick outside the menu.
