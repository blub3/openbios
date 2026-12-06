# The waits before `cpu_xenon_init`

State: 2026-12-06. Branch `claude/early-waits`, cut from
`codex/usb2-ssd-boot` at `bcbf8fd`. Written by the `firmware` thread in the
host lane: nothing was run on the console for it.

Marks as in `boot-settings.md` and `timebase.md`: **[read]** in this
repository at `bcbf8fd`; **[read, web]** in a public source saved at a fixed
commit and read with its line numbers (section 2); **[record]** measured on
the console, file named (under `osx360/session-baseline/` unless said);
**[inference]**.

## Why

While reading where the declared time base comes from (`timebase.md`,
section 1), one fault turned up: the 1080p probe waits before the firmware
has set its own tick count, so its waits are 25 times shorter than written.
This study asks what each of those waits is for, what the device behind them
needs, and whether the short waits could explain a start that ends without a
picture; and whether the fault can be fixed without changing anything else.

## 1. What waits before `cpu_xenon_init`

**The tick count.** `udelay` waits `timer_freq / 1000000` whole time base
ticks per microsecond; `mdelay(n)` is `udelay(n * 1000)`
(`drivers/timer.c`, lines 82 to 100) [read]. `timer_freq` starts at
`10000000 / 4` = 2,500,000 (line 82) and becomes 50,000,000 only in
`cpu_xenon_init` (`arch/ppc/xbox360/init.c`, line 572) [read]. With
2,500,000 a microsecond is 2 ticks; the time base runs at about 50 MHz
(`timebase.md`), so 2 ticks last about 40 ns instead of 1 µs [inference].

**The order.** `arch_of_init` calls `openbios_init` (line 821),
`modules_init` (822), `setup_timers` (823, empty on PowerPC:
`drivers/timer.c` lines 74 to 77), `xbox360_try_1080p` (824), and
`cpu_xenon_init` only at line 847 [read]. In the base build's file the
probe's `mdelay(5)` is the call at `0x07E09AE8` and the store to
`timer_freq` (`stw r3,544(r9)`, `0x07EB0220`) is at `0x07E0A018`, after it
[read: the base build disassembled, `osx360/firmware-builds/earlywaits-c39bac8-local/README.md`].
The order has been the same since the probe was added (`948ad0b`,
2026-11-21, "Xbox 360: Test captured 1080p60 mode on Slim": the probe at
line 796, `cpu_xenon_init` at 819) [read]: **the probe has never run with
its written waits.**

**Nothing else waits that early.** In the base build's call graph (every
direct call in the linked file), nothing reached from `openbios_init` or
`modules_init` calls `udelay`, `mdelay`, `ndelay` or `_wait_ticks`; the
USB and EHCI waits (`ehci_disable`, lines 918 and 919; the USB drivers)
and the boot wait (`xbox360_boot_wait`, line 809, through the Forth word
`xbox360-boot-wait`) run after `cpu_xenon_init` [read]. Forth code that
runs inside `openbios_init` is not in a call graph; the Forth `ms` word
does not use `mdelay` on this platform (comment at line 806) [read].

**The three waits of the probe** [read; the times are inference]:

| Where | What it waits for | Written | With 2 ticks per µs |
| --- | --- | --- | --- |
| `xbox360_smc_i2c`, lines 160 and 161 | the system controller's send mailbox to be free (`0xEA001084` bit 2), polled with `mdelay(1)` | up to 100 ms, then the message fails | up to about 4 ms |
| `xbox360_smc_i2c`, lines 166 to 176 | the system controller's reply (`0xEA001094` bit 2; a reply starting `0x11` ends the wait, `data[1] == 0` is success; other messages are read and dropped), polled with `mdelay(1)` | up to 100 ms, then the message fails | up to about 4 ms |
| `xbox360_try_1080p`, line 394 | after the six ANA writes (`0xD0`, `0xD1`, `0x12` to `0x15`, each read back) and before the three HDMI writes, with the transmitter switched off (`ANA 0` = 0, line 386) | 5 ms | about 0.2 ms |

On the way that succeeds the probe sends 30 messages through the system
controller: 1 read of `ANA 0`, 6 ANA reads and 3 HDMI reads to save the old
values, `ANA 0` = 0, 6 ANA writes each read back, 3 HDMI writes each read
back, `ANA 0` = its old value (lines 366 to 402) [read]. The transmitter is
off between `ANA 0` = 0 and the last message: for 18 messages and the
settle wait [read].

**What a short wait can do** [inference from the code]:

- A poll that gives up after about 4 ms fails its message. Before the
  first write the probe then returns "skipped: ..." and the start stays at
  720p. After a write it takes the restore path (lines 431 to 442) and
  returns "720p retained after SMC failure", or "SMC failure and
  incomplete transmitter rollback" if a message of the restore fails too.
- A reply that comes after its poll gave up stays in the mailbox and is
  read as the reply of the next message: the next read would get old data
  (its readback check fails and the probe restores) and the next write
  would be taken as done.
- The settle wait: the firmware's sequence switches the transmitter off,
  changes its clock registers and writes HDMI registers about 0.2 ms
  later, where 5 ms were meant. The readbacks show that the registers
  hold their values, not that the clock has settled.
- Only the last two cases can leave the transmitter off or wrongly set,
  which is the only way the probe itself could leave the screen without a
  picture. Every other failure leaves 720p.

## 2. What the device needs, by public sources

Read on 2026-12-06 on the owner's terms of 12:24 (`osx360/CLAUDE.md`,
section 8). The files were saved at a fixed commit in a folder of their own
(`/tmp/claude-1000/s/970994538737/scratchpad/web-sources-2026-12-06-earlywaits/`,
with `SHA256SUMS`; the Linux patch in
`.../web-sources-2026-12-06-timebase/`, named in `timebase.md`; scratch
folders of the session, the addresses give the same bytes) and read with
line numbers by `python3 -I`; nothing was run.

| Source (address, commit) | Lines | What it does |
| --- | --- | --- |
| libxenon, `libxenon/drivers/xenon_smc/xenon_smc.c` (`Free60Project/libxenon` `6be28d945d6a`, `master` on 2026-12-06) | 28 | sending waits for `SMC_BASE + 0x84` bit 2 with no time limit and no delay |
| the same | 37 to 50, 98 to 118 | receiving polls `SMC_BASE + 0x94` bit 2 with no time limit and no delay; `0x83` messages (power, remote, tray) are handled and skipped |
| the same | 120 to 170 | ANA write `11 60 00 F0 00 00 reg 00 value`, ANA read `11 10 05 F0 00 F0 reg`: the firmware's messages (lines 200 and 211) |
| the same | 192 to 230 | HDMI and other I2C registers: device `0xBD` for addresses from `0x200`, `0xB9` below; the firmware's HDMI messages use `0xBD` (lines 183 and 190) |
| libxenon, `libxenon/drivers/xenos/xenos.c` (same commit) | 61 to 152 | its own mode setup (`xenos_init_ana_new`) on Corona and Winchester boards: `udelay(1000)` after each step of its clock setup (lines 94, 97, 100, 102, 109, 132, 144) and `udelay(5000)` between `ANA 0` = `0x181` and `ANA 0` = `0x81` with HDMI (147 to 149); no comment says why |
| libxenon, `libxenon/drivers/xenon_sound/sound.c` (same commit) | 25 to 37 | the HDMI audio writes the firmware copies (`xbox360_hdmi_audio`, init.c lines 228 to 233), with no wait between them |
| Xbox 360 Linux patch `patch-6.18-xenon0.30.diff` (`Free60Project/linux-kernel-xbox360` `b49adaf66ef5`), `drivers/xenon/smc-core.c` | 5429 to 5437, 5453 to 5454 | sending and receiving wait for the same two bits with no time limit; the comment at 5453: "wait for reply, maybe a timeout?" |
| the same, `drivers/char/xenon_ana.c` | 2130 to 2148 | the same ANA messages as libxenon and the firmware |

**What follows** [inference]:

- The system controller's message path needs no fixed wait: every public
  driver waits for the mailbox bits, as the firmware does. The firmware's
  100 ms limits are its own safety margin, and no source gives a time the
  controller takes to answer.
- The clock change does want waits in the one public mode setup there is:
  libxenon waits 1 ms after each step and 5 ms in its HDMI step. The
  firmware's sequence is not libxenon's (its values come from retail
  captures, `init.c` line 335, `948ad0b`), and no public source describes
  that sequence or its timing. The 5 ms the firmware's author wrote fits
  libxenon's waits; the 0.2 ms the firmware runs is shorter than any wait
  libxenon makes around its clock.

## 3. The record: did the short waits ever show?

- **Every recorded start programmed 1080p.** All 14 device tree captures
  under `session-baseline/` read `"xbox360-mode-test" = <"programmed
  experimental 1080p60">`; none reads "skipped", "720p retained" or "SMC
  failure", and no other record names those strings [record]. Every saved
  boot log that shows the framebuffer driver has it at 1920x1080
  ("attached to inherited 1920x1080 framebuffer") [record: five logs,
  `2026-12-05-xell-low-load/ref-gpudev/system-log-kernel.txt` and the K1,
  K2, G1 and T0b logs of `2026-12-06-eject-stop/`].
- **The three starts without a picture** (2026-12-06, K1, K2 and G1, eject
  starts of the `smp6c` profile, `2026-12-06-eject-stop/RESULTS.md`, lines
  26 to 29 and 85 to 100): the probe succeeded on all three (K1's device
  tree; `XenonFramebufferTest` at 1920x1080 in `K1-`, `K2-` and
  `G1-system-log-this-boot.txt`), and the graphics driver's command ring
  stood at `rptr=0x410 wptr=0x412` with `XenosSurface: FAIL` [record].
  The same probe code with the same short waits ran on every eject start of
  `GDVFIX.ELF` (four on 2026-12-06, `2026-12-06-eject-fix/RESULTS.md`) and
  of `gpudev` (2026-12-05 21:50), whose driver does not use the ring, and
  each showed the desktop [record].
- **So the short waits do not explain those starts** [inference from the
  record]: the probe left 1080p programmed each time, and the picture was
  lost later, in the graphics driver. They could explain one only through a
  late reply or an unsettled clock (section 1), and the record shows
  neither.

## 4. The candidate

One commit on `claude/early-waits`, `c39bac8`:

- `drivers/timer.c`: under `CONFIG_XBOX360` (defined for this target in
  `obj-ppc/target/include/autoconf.h`, already used by `drivers/ide.c` and
  `drivers/pci.c`) `timer_freq` starts at 50,000,000, the value of
  `XBOX360_TIMEBASE_FREQ`. Other PowerPC targets keep `10000000 / 4`.
  `cpu_xenon_init` sets the same value again and is unchanged.
- `tests/xbox360-timer-start-test.py`, in the workflow: the starting value
  equals `XBOX360_TIMEBASE_FREQ`, is whole ticks per microsecond, and, with
  a built file, is in the file.

**Why not move the store** to the top of `arch_of_init`: that changes
`arch_of_init`'s code and moves every function after it, as the time base
candidate did (`timebase.md`, section 4). A different starting value
changes one word of data and no code: the order stays, and only the length
of the probe's waits changes. The firmware file differs from the base's in
those 4 bytes (section 5).

**What changes on the console** [inference]: the probe's three waits last
as written. A message's reply is then looked at right after sending and
then once per millisecond, so each of the 30 messages takes at least about
1 ms if the controller does not answer at once (before: about 40 µs steps),
and the settle wait lasts 5 ms. The probe would take about 35 ms or more
(before: 30 times the controller's answering time, plus 0.2 ms), and the
transmitter would be off for about 25 ms or more. How long the controller
takes to answer is not measured. Everything after `cpu_xenon_init` waits as before. Tiger
gets the same device tree (`timer_freq` is not in it).

**What it is not:** a fix of a seen failure. The probe has worked on every
recorded start with its short waits. The candidate makes its waits what was
written, and closer to libxenon's around a clock change, at the price of a
timing the probe has never run with.

## 5. Checks on the host

`osx360/firmware-builds/earlywaits-c39bac8-local/README.md`: the base and
the candidate built side by side in the workflow's image; of 121 objects,
archives and dictionaries only `timer.o` and `libdrivers.a` differ; the
firmware files differ in 4 bytes (`0x07EB0220`, `002625a0` to `02faf080`);
the symbol tables are identical.

## 6. Console test

Not run. Criteria, written before any start:
`osx360/session-baseline/2026-12-06-early-waits/criteria.md`.
