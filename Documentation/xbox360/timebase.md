# The time base rate the firmware declares

State: 2026-12-06. Branch `claude/timebase-rate`, cut from
`codex/usb2-ssd-boot` at `bcbf8fd`. Written by the `firmware` thread in the
host lane: nothing was run on the console for it.

Marks as in `boot-settings.md`: **[read]** in this repository at `bcbf8fd`;
**[read, web]** in a public source saved at a fixed commit and read with
its line numbers (section 2); **[record]** measured on the console, file
named (under `osx360/session-baseline/` unless said); **[inference]**.

## Why

On 2026-12-06 the console's clock lost about 19 s in 2 h 23 min against
the PC (0.22%), and was 0 s off right after the next boot (the boot sets it
from the system controller) [record: the lead's note to `firmware`,
`osx360/coordination/notes/firmware.md`, 12:41]. Tiger counts time with the
processor's time base at the rate the firmware declares. A declared rate
0.22% above the real one gives exactly such a loss.

## 1. Where the firmware's 50,000,000 comes from

- One constant, `XBOX360_TIMEBASE_FREQ` = 50000000
  (`arch/ppc/xbox360/xbox360.h`, line 26), there since the first xbox360
  commit, `8a3d5cf` ("Add xbox360 ppc target", 2026-06-29) [read]. No
  source or measurement is named for it.
- `cpu_xenon_init` (`init.c`, lines 572 to 586) sets `timer_freq` to it,
  declares it as `timebase-frequency` of `/cpus/PowerPC,Xenon`, and declares
  `bus-frequency` as 4 times it (200,000,000) and `clock-frequency` as
  `XBOX360_CPU_FREQ`, 3,200,000,000 (line 27) [read].
- Tiger reports what was declared: `hw.tbfrequency: 50000000`,
  `hw.busfrequency: 200000000`, `hw.cpufrequency: 3200000000` [record:
  `2026-12-05-xell-low-load/ref-gpudev/sysctl-hw.txt`, lines 12, 15, 22;
  the device tree's `"timebase-frequency" = <02faf080>` in every capture].

**What else in the firmware uses a rate** [read]:

| Where | What | With 50 MHz |
| --- | --- | --- |
| `drivers/timer.c`, lines 82 to 100 | `udelay` waits `timer_freq / 1000000` whole ticks per microsecond; `mdelay` and `ndelay` call it | 50 ticks per µs, exact |
| `arch/ppc/xbox360/methods.c`, lines 131 to 153 | the client interface's `milliseconds` (BootX calls it) divides the time base by `timer_freq` | |
| `init.c`, lines 807 to 810, `xbox360.fs` line 115 | the autoboot's wait, `mdelay(100)` per step | |
| `drivers/timer.c`, line 82 | `timer_freq` starts at **2,500,000** and becomes 50,000,000 only in `cpu_xenon_init` | see below |

**A fault on the way, not changed here.** `arch_of_init` calls
`xbox360_try_1080p` (`init.c` line 824) before `cpu_xenon_init` (line 847).
The 1080p probe and the system controller's I2C messages it sends wait with
`mdelay` (lines 161, 175, 394) while `timer_freq` is still 2,500,000: 2
ticks per "microsecond" instead of 50, so every wait there is 25 times
shorter than written (`mdelay(5)` after the ANA writes lasts about 0.2 ms;
the I2C poll gives up after about 4 ms, not 100 ms) [read; inference for
the times]. It has worked on every start so far. A fix (set `timer_freq` at
the top of `arch_of_init`) changes the video start's timing and needs a
console test of its own.

## 2. What public sources say about the rate

Read on 2026-12-06 on the owner's terms of 12:24 (`osx360/CLAUDE.md`,
section 8). The files were saved at a fixed commit in a folder of their own
(`/tmp/claude-1000/s/970994538737/scratchpad/web-sources-2026-12-06-timebase/`,
with `SHA256SUMS`; a scratch folder of the session, the addresses give the
same bytes) and read with line numbers by `python3 -I`; nothing was run.

| Source (address, commit) | Line | Rate |
| --- | --- | --- |
| libxenon, `libxenon/drivers/ppc/timebase.h` (`Free60Project/libxenon` `6be28d945d6a`, `master` on 2026-12-06) | 6: `#define PPC_TIMEBASE_FREQ (3192000000LL/64LL)` | **49,875,000** |
| libxenon, `libxenon/drivers/time/time.c` (same commit) | 12 to 25: `udelay`, `mdelay`, `delay` from `PPC_TIMEBASE_FREQ` | the same |
| libxenon's history of `timebase.h` (`gh api`, commits of the file) | `3c42ef5` 2009 "add libxenon": `3192000000L/64`; `11179fb` 2010-12-15 "timebase: fixed timebase frequency": 50,000,000; `983eba3` 2011-09-13 "timebase: preciser frequency": back to `3192000000LL/64LL` | 49,875,000 since 2011 |
| XeLL-Reloaded, `source/lv1/time.c` (`Free60Project/xell-reloaded` `b1bb00b51df8`, `master` on 2026-12-06; one commit, 2011-08-30) | 3: `#define PPC_TIMEBASE_FREQ 50000000L` | 50,000,000 |
| XeLL-Reloaded, `source/lv2/linux/xenon.dts` (same commit), the tree XeLL hands to Linux | 48, 66, 77: `timebase-frequency = <50000000>; /* 50 MHz */`, `clock-frequency = <3200000000>` | 50,000,000 |
| Xbox 360 Linux patch, `patch-6.18-xenon0.30.diff` (`Free60Project/linux-kernel-xbox360` `b49adaf66ef5`) | 109: `timebase-frequency = <0x2FAF080>; // 50 MHz` in `arch/powerpc/boot/dts/xenon.dts`; 1429: `.calibrate_decr = generic_calibrate_decr` (takes the tree's value, measures nothing) | 50,000,000 |
| Free60 wiki, `docs/Hacks/Reset_Glitch_Hack.md` (`Free60Project/wiki` `f3d099ff10b7`) | 91 to 97: on slims a "27Mhz master 360 crystal" and the HANA chip's "configurable PLL registers for the 100Mhz clock that feeds CPU and GPU" | none given |

**Where they agree:** the core clock is about 3.2 GHz and the time base is
the core clock divided by 64 (both values above are exactly that for their
core clock). **Where they do not:** whether the core clock is 3.200 or
3.192 GHz. XeLL and the Linux port declare 50 MHz and take it as given;
libxenon declared 49.875 MHz, went to 50 MHz for nine months, and went back
to 49.875 MHz calling it "preciser". None of them shows a measurement. A
100 MHz reference times 32 would give 3.2 GHz exactly; the wiki's 100 MHz is
a name, not a measured value [inference].

**The console's one measurement** (2026-12-06): 19 s in 8580 s is 0.221%
slow. Against a real rate `R`, a declared 50,000,000 makes Tiger's clock
run at `R / 50,000,000`, so `R` is about 49,889,000. The reading has about
±1 s at each end (whole seconds, and the clock set at boot to a whole
second, so 17 to 21 s), and `R` lies between about 49,878,000 and
49,901,000: 49,875,000 is just outside, 50,000,000 far outside [inference
from one record]. **No
number is taken as hardware fact here**: the candidate is libxenon's value,
and the console test below measures the result.

## 3. The candidate

Two commits on `claude/timebase-rate`:

1. `43e536a` names the declared rate apart from the firmware's own count:
   `XBOX360_TIMEBASE_DECLARED` (the device tree's `timebase-frequency`) and
   `XBOX360_BUS_FREQ` (`bus-frequency`, 200,000,000, as before), both equal
   to what was declared before. The firmware's own count stays
   `XBOX360_TIMEBASE_FREQ`. Expected: the same firmware file as the base.
2. `1618c50` sets `XBOX360_TIMEBASE_DECLARED` to 49,875,000. Only
   `timebase-frequency` changes (`0x02faf080` to `0x02f90838`).

Why the firmware's own count stays at 50 MHz: `udelay` waits whole ticks
per microsecond (`timer_freq / 1000000`). At 49,875,000 that is 49 ticks,
1.75% shorter than asked at the real rate, and the firmware's waits on
hardware (EHCI, the system controller) would become shorter than written.
At 50 they are 0.25% longer than written if the real rate is 49.875 MHz:
the safe side. The client interface's `milliseconds` (BootX's clock) keeps
the same count, 0.25% slow at most.

Not changed: `clock-frequency` (3.2 GHz) and `bus-frequency`. If the test
shows 49.875 MHz right, a core clock of 3.192 GHz would follow, and a
`bus-frequency` of 199.5 MHz by the same ratio [inference]; each is a
change of its own, with its own reason to make it.

## 4. Checks on the host

`osx360/firmware-builds/timebase-1618c50-local/README.md`: the three
commits built side by side in the workflow's image; what differs.

## 5. Console test

Not run. Criteria, written before any start:
`osx360/session-baseline/2026-12-06-timebase/criteria.md`.
