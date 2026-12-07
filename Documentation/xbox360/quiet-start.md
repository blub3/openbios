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
| Q5 | Profile and kind of boot | the quiet entry is the default; `vm_page_bootstrap` 64684 free pages with the driver cache (the firmware's claimed range is unchanged) |
| Q6 | The check sheet | 0 failures, HEALTH PASS |

A failed start on the console (text shown by `panic`) is not part of this
run: it would need a file that fails on purpose.
