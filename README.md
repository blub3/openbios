# OpenBIOS for OSX360

This experimental fork of [osx360/openbios](https://github.com/osx360/openbios) extends the original Xbox 360 port of [OpenBIOS](https://github.com/openbios/openbios), the IEEE 1275 Open Firmware implementation. The upstream [OSX360 project](https://github.com/osx360) provides the Xbox 360 firmware port and Mac OS X boot support. This fork adds USB 2.0 storage, Tiger SSD autoboot, a start from the eject button, a firmware file that every XeLL build accepts, and firmware handoffs for native HDMI and Xenos GPU tests. It is the firmware of the companion [OSX360 drivers](https://github.com/blub3/osx360-drivers).

## Where the project stands

State on 2026-12-15. Upstream's Xbox 360 port dates from June to October 2026. This fork added its firmware work between 2026-11-14 and 2026-11-23, and more changes on this branch on 2026-12-05 and 2026-12-06 (the low-load file and the eject start fix) and on 2026-12-15 (17:19, the declared time base: the console's clock is 0.047 s an hour off where it was 9.07 s off). Work for a first start of Mac OS X Leopard went on in branches named `firmware/*`; none of it is on this branch. On 2026-12-13 it led to the first start of Leopard's kernel on the console and, in the evening, to Leopard's desktop (test firmware from a `firmware/*` branch, with the drivers' test archive). A start of Leopard from a single disk failed at XeLL on 2026-12-15, and the owner set the Leopard work aside until all drivers exist. Tiger runs on this firmware. The default boot of the companion drivers runs three processors (hardware threads 0, 2 and 4) since 2026-12-14, started by the drivers with no change in the firmware; more than three still end in a stop of the console after minutes to hours (see the [drivers page](https://github.com/blub3/osx360-drivers#the-open-problem-more-than-one-processor)).

| Area | State | Last shown on the console |
| --- | --- | --- |
| USB 2.0 storage (boot stick, SSD) | Works. | 2026-12-15 |
| Tiger SSD autoboot: XeLL, OpenBIOS, Tiger | Works. | 2026-12-15 |
| Start from the eject button, without the Aurora dashboard | Works. A start from Mac OS X still ends in the dashboard. | 2026-12-15 |
| Firmware file for newer XeLL builds (low-load copy) | Works. Tested from the dashboard's XeLL and from the XeLL in the flash. | 2026-12-06 |
| Native HDMI timing handed to Tiger | Works at 720p and 1080p. | 2026-11-21 (both), 2026-12-12 (1080p) |
| Time base declared to the operating system | **Works, since 2026-12-15 on this branch** (merge [`25fed03`](https://github.com/blub3/openbios/commit/25fed03), 17:19). The device tree's `timebase-frequency` is 49,875,000 Hz (3.192 GHz / 64, the rate libxenon declares) in place of 50,000,000; the firmware's own count, `bus-frequency` and `clock-frequency` are unchanged. With 50,000,000 declared, the console's clock ran 2,512.4 ppm slow (9.07 s an hour). Console test on 2026-12-15 with the default's drivers on three processors (started by the eject button, eight checks, no hang): over 60 minutes the clock ran 13.0 ppm slow, 0.047 s an hour. The same code as a test firmware on 2026-12-06 ran 14.5 ppm slow against 2,513.3 ppm. Not shown: a day-long clock. | 2026-12-15 |
| Scanout buffers for the GPU driver's flips | Works. Ordered flips, none dropped. | 2026-11-23 |
| Keyboard through OHCI fallback | Works with the tested wired keyboard. | 2026-11-14 |
| Waiting for a USB disk plugged in after XeLL | In test, on a `firmware/*` branch. Tiger started from an SSD plugged in at that moment. The length of the wait was not recorded. | 2026-12-13 |
| Command blocks to USB disks | **In test, ran once.** Every USB disk command went out with a wrong length byte: a bit-field that the PowerPC compiler places in the byte's high bits. The SSD and the boot stick tolerate it; the Leopard disk's USB bridge did not. With it corrected, in test firmware on `firmware/*` branches, the firmware read the Leopard disk, and also the stick and the SSD (Tiger started, health check passed). The same bug is in every firmware file of this branch. | 2026-12-13 |
| Leopard start | **In test: Leopard reached its desktop once.** On 2026-12-13 BootX loaded Leopard's kernel (Darwin 9.8.0, Mac OS X 10.5.8) from the Leopard disk at 08:32 with a test firmware; that run stopped at "Still waiting for root device". Later the same day Leopard found its root disk, and in the evening, with the drivers' test archive `lap1` (which among other things emulates AltiVec instructions in the kernel), it reached its desktop: login at the console at 21:38, one processor, software graphics. The test firmware of that run is built from the branch `firmware/lgx-usbstall`, which is not on this branch. Leopard is slow (272 MB for the system, heavy paging) and not usable day to day yet. The network works under Leopard with the project's Ethernet driver; that is the drivers' part, see the [drivers page](https://github.com/blub3/osx360-drivers). **On 2026-12-15 (08:03 to 08:19) a start from a single Leopard disk, with no Tiger disk and no stick on the console, failed at XeLL: its list showed no USB mass-storage device; the cause is not established.** The owner then set the Leopard work aside until all drivers exist, because the console has too little memory for a pleasant experience. | 2026-12-15 |
| Settings kept across restarts | **Open.** The firmware's NVRAM is in RAM only; the console has no boot arguments of its own. | – |
| USB hubs at high speed, hot plug, UAS | **Open.** Outside the implemented path. | – |
| Installing Tiger from DVD onto the USB SSD | **Open.** The installer sees and formats the SSD, but rejected it as a target ("cannot start up from this volume"). The cause is not established. | – |

**How the work is done.** [blub3](https://github.com/blub3) owns the console, starts every boot by hand and tests each firmware build on it. The firmware changes were written with Codex, and the later work with Claude. A result counts only when it was seen on the console.

## Latest milestones

Newest first.

| Date | Milestone |
| --- | --- |
| 2026-12-15 | **The time base is declared as 49,875,000 Hz and is on this branch** (merge [`25fed03`](https://github.com/blub3/openbios/commit/25fed03), 17:19; the device tree's `timebase-frequency` only). Over 60 minutes on the console with the default's drivers the clock ran 13.0 ppm slow (0.047 s an hour) against 2,512.4 ppm (9.07 s an hour) with 50,000,000 declared. The companion drivers' default boot uses this firmware since 17:17 (`L3T.ELF`, built from `1618c50`). [Drivers page](https://github.com/blub3/osx360-drivers) |
| 2026-12-15 | **A start of Leopard from a single disk failed at XeLL** (08:03 to 08:19): with the Tiger disk and the stick unplugged, XeLL's list showed no USB mass-storage device. The cause is not established. The owner set the Leopard work aside until all drivers exist. Nothing on this branch changed for it. |
| 2026-12-13 | **Leopard reached its desktop on the Xbox 360 for the first time** (login at the console, 21:38), with a test firmware built from `firmware/lgx-usbstall` and the drivers' test archive `lap1`. One processor, software graphics, slow. Its Ethernet works with the project's driver ([drivers page](https://github.com/blub3/osx360-drivers)). Not usable day to day yet. In test; one start; the firmware is not on this branch. |
| 2026-12-13 | **Leopard's kernel started on the Xbox 360 for the first time** (08:32). The firmware read the Leopard disk once its USB command blocks carried the right length byte, and BootX loaded the kernel. It stops at "Still waiting for root device". In test, on the branches `firmware/lgx1-usbstall` and `firmware/lgx-usbstall`; the fix is not on this branch yet. |
| 2026-12-13 | The cause of the stop at the Leopard disk (earlier the same morning: a USB transfer error after the firmware found the disk) is found: a wrong length byte in every command block, in all firmware files so far. Tiger on the corrected firmware read the stick and the SSD. |
| 2026-12-13 | A firmware that waits up to 120 s for a USB disk plugged in after XeLL. XeLL stopped when the Leopard disk was already on the bus (2026-12-12), so the disk has to come later. Tiger started from an SSD plugged in at that moment. In test, on the branches `firmware/lgr-usbwait` and `firmware/lgr1-usbwait`. |
| 2026-12-12 | A build that hands `-v` (verbose boot) to the kernel through a settings slot in the firmware file started Tiger and showed the boot text. Builds that show AltiVec to Leopard exist. |
| 2026-12-06 | The eject start's stop is fixed: the interrupt controller's page stays mapped. Four eject starts and one dashboard start booted to the desktop; the health check passed on the first eject start and on the dashboard start. [Record](Documentation/xbox360/xell-low-load.md) |
| 2026-12-05 | The low-load copy: newer XeLL builds refuse the firmware as built, because it loads at `0x07E00000`. The copy loads at `0x02800000` and runs at the same address. It booted Mac OS X from both XeLL builds. [Record](Documentation/xbox360/xell-low-load.md) |
| 2026-11-23 | Scanout buffers for queued VBlank flips; the WindowServer test firmware released. |
| 2026-11-21 | Native HDMI timing passed to Tiger. |
| 2026-11-14 | USB 2.0 storage and Tiger SSD autoboot. |

```mermaid
gantt
    title OpenBIOS fork for OSX360, 2026
    dateFormat YYYY-MM-DD
    axisFormat %d %b
    section Firmware on this branch
    USB 2.0 storage and Tiger SSD autoboot   :milestone, 2026-11-14, 0d
    HDMI audio and 1080p tests               :done, 2026-11-20, 2d
    Native HDMI timing passed to Tiger       :milestone, 2026-11-21, 0d
    Scanout buffers for VBlank flips         :milestone, 2026-11-23, 0d
    Low-load file for newer XeLL builds      :milestone, 2026-12-05, 0d
    Eject start fix                          :milestone, 2026-12-06, 0d
    Time base declared, 49,875,000 Hz        :milestone, 2026-12-15, 0d
    section Firmware on test branches
    Waiting for a USB disk and Leopard files :active, 2026-12-11, 2026-12-13
    First Leopard kernel start               :milestone, 2026-12-13, 0d
    Leopard at the desktop                   :milestone, 2026-12-13, 0d
```

| Effort up to 2026-12-15 | |
| --- | --- |
| Commits over upstream | 33 on this branch, 28 of them not merges |
| Size of the change | 37 files, with 3,438 lines added and 100 removed against upstream `master` |
| Test branches | Single-purpose branches for the HDMI and 1080p experiments, for the low-load file, and for the Leopard work |
| Host tests | Four: the EHCI transfer path, the keyboard start, the EHCI handoff and the XeLL load models. They run on every push. |
| Last change to the firmware source on this branch | 2026-12-15 (the time base declaration, written on 2026-12-06 and tested on 2026-12-15) |

## How the console boots

1. XeLL starts, from the Aurora dashboard or, since 2026-12-06, from the console's flash by the eject button when the console is off.
2. XeLL loads `openbios-xbox360.elf` from the USB stick (a low-load copy for newer XeLL builds).
3. OpenBIOS starts Tiger's `BootX` from the USB SSD, with the drivers archive that the chosen profile names. [Drivers](https://github.com/blub3/osx360-drivers)

## What works, with the record

| Area | Verified result |
| --- | --- |
| USB 2.0 storage | On an Xbox 360 Trinity, a directly attached SanDisk boot stick and an Intenso 120 GB SSD in a USB enclosure negotiated EHCI at 480 Mbit/s and received distinct disk paths. The figure is the negotiated link speed. |
| Keyboard fallback | The tested wired Apple keyboard worked through OHCI fallback while the two drives used EHCI. |
| Tiger SSD autoboot | Aurora → XeLL → OpenBIOS reached the desktop from an SSD cloned from a Power Mac G5 running Tiger 10.4.11 (8S165). A five-second keyboard cancellation window and a `mac-boot` command are available at the OpenBIOS stage. |
| Low-load copy and eject start | The copy boots Mac OS X from the dashboard's XeLL and from the XeLL in the flash (eject button), tested on 2026-12-05 and 2026-12-06. The device tree equals the earlier firmware's, apart from addresses and counters of Mac OS X's boot. [Test record](Documentation/xbox360/xell-low-load.md) |
| Native HDMI | OpenBIOS supplies the Slim's captured 720p timing and the native 1080p timing to Tiger. With the companion drivers, the TV confirmed both modes and audio played in both. |
| Time base | The device tree declares 49,875,000 Hz, from 3,192,000,000 / 64 (libxenon's rate; XeLL-Reloaded and the Xbox 360 Linux port declare 50 MHz and do not measure it). The console's clock lost about 19 s in 2 h 23 min against 50 MHz on 2026-12-06. Measured with the corrected value: 14.5 ppm slow as a test firmware on 2026-12-06, 13.0 ppm slow over 60 minutes on 2026-12-15 (seven samples in 3,609 s, three processors). [Merge `25fed03`](https://github.com/blub3/openbios/commit/25fed03) |
| Xenos scanout | Separate firmware builds reserve scanout storage for double buffering and queued triple buffering. The driver tests verified ordered VBlank flips, with zero dropped or out-of-order frames in the queued test. |
| WindowServer test profiles | `WINAUTO.ELF` and `WINOVR.ELF` cold-booted Tiger with their matching driver archives. The overlapping profile passed two unarmed moves with eight ordered GPU fences per move and complete clipped and on-screen pixel checks. [Firmware prerelease](https://github.com/blub3/openbios/releases/tag/gpu-fw-windowserver) |
| Waiting threads | XeLL enters the image with threads 1–5 at offset `0x60`, and this firmware parks them there in a `b .` loop. Because OpenBIOS is linked at `0x07E00000`, outside Tiger's memory, the five threads stay parked and reachable after boot. The drivers use this loop to start more processors with no firmware change. The low-load copy sends the threads to the same place. Measurements showed XeLL leaves all six threads with identical HID, LPCR and HRMOR settings and synchronized time bases. The cause of the stops with more than one processor is not known. [SMP design](https://github.com/blub3/osx360-drivers/blob/main/docs/smp-design.md) |

The Tiger DVD installer can see and format the USB SSD. Direct installation from DVD to that SSD remains open. The EHCI path is scoped to directly attached Bulk-Only Transport devices. EHCI hub transactions, periodic transfers, UAS and hotplug are outside the implemented path. [Hardware results](Documentation/xbox360/hardware-results.md) · [USB 2.0 implementation notes](Documentation/xbox360/usb2-bringup.md)

## Branches and firmware tags

- [`codex/usb2-ssd-boot`](https://github.com/blub3/openbios/tree/codex/usb2-ssd-boot) is the default branch. It includes the native HDMI timing handoff, the low-load copy, the eject start fix and, since 2026-12-15, the declared time base, and uses the standard `Xbox360.mkext` name.
- [`gpu/quartz-extreme`](https://github.com/blub3/openbios/tree/gpu/quartz-extreme) records the firmware sources and archive names used by the GPU test profiles. Quartz Extreme status is tracked in the companion drivers repository. [Firmware profile guide](https://github.com/blub3/openbios/blob/gpu/quartz-extreme/Documentation/xbox360-gpu-profiles.md) · [Driver milestone tracker](https://github.com/blub3/osx360-drivers/blob/main/docs/gpu-milestones.md)
- `firmware/*` hold the work for a first Leopard start: the disk wait, the settings slot for `-v`, the corrected USB command blocks (`firmware/lgx1-usbstall`, `firmware/lgx-usbstall`) and builds that show AltiVec to Leopard. They are in test and not merged into the default branch.
- [`claude/smp`](https://github.com/blub3/openbios/tree/claude/smp) is the base for SMP firmware work. More than one processor needed no firmware change.

| Firmware source tag | Use |
| --- | --- |
| [`gpu-fw-native-hdmi`](https://github.com/blub3/openbios/tree/gpu-fw-native-hdmi) | Native HDMI test and the base ELF for archive-name variants, including `WINTILE.ELF`, `WINAUTO.ELF` and `WINOVR.ELF`. |
| [`gpu-fw-vblank-reserve`](https://github.com/blub3/openbios/tree/gpu-fw-vblank-reserve) | Double-buffered scanout retry. |
| [`gpu-fw-vblank-queue`](https://github.com/blub3/openbios/tree/gpu-fw-vblank-queue) | Triple-buffered scanout with queued VBlank flips. |

## Build and test

From the repository root, build the Xbox 360 PowerPC target with the project builder image and Docker.

```sh
docker run --rm -v "$PWD:/src" -w /src ghcr.io/openbios/openbios-builder:master sh -c './config/scripts/switch-arch xbox360-ppc && make -j2'
```

The build writes `obj-ppc/openbios-xbox360.elf`. Record the source commit and builder image digest alongside the ELF checksum for repeatable builds. GitHub Actions builds every push, runs the host tests and stores the low-load copies. [General OpenBIOS build notes](README)

Run the host simulations with Python 3 and a C compiler with sanitizer support. These exercise selected firmware paths using mocked hardware. Real DMA, cache behavior and OS handoff are covered by console testing.

```sh
python3 tests/ehci-transfer-test.py
python3 tests/usb-keyboard-init-test.py
python3 tests/ehci-handoff-test.py
python3 tests/xbox360-xell-load-test.py obj-ppc/openbios-xbox360.elf
```

XeLL builds from October 2026 on refuse the ELF as built, because it loads at `0x07E00000`. Make a copy that every XeLL build accepts; the firmware still runs at the same address. Tested on the console on 2026-12-05 and 2026-12-06: the copy boots Mac OS X from the XeLL Aurora starts and from the XeLL in the flash (eject button). [Background and tests](Documentation/xbox360/xell-low-load.md)

```sh
python3 utils/xbox360-low-load.py obj-ppc/openbios-xbox360.elf openbios-xbox360-lowload.elf
```

## Boot the tested USB layout

On the tested setup, XeLL launches the ELF from a FAT32 boot stick. Place `openbios-xbox360.elf` and the matching `Xbox360.mkext` at its root. Use a separate SSD with an existing Tiger system on an Apple Partition Map disk. Keep a known-working XeLL entry available when testing firmware changes. [Companion OSX360 drivers](https://github.com/blub3/osx360-drivers) · [Experimental ELF and mkext pairings](https://github.com/blub3/osx360-drivers/blob/main/docs/gpu-boot-profiles.md)

The simple `kboot.conf` below uses the boot stick at `uda0`.

```text
#KBOOTCONFIG
default=openbios
timeout=0
openbios="uda0:/openbios-xbox360.elf"
```

The OpenBIOS countdown is separate from the XeLL menu. Press any key during the OpenBIOS countdown to reach its prompt. The tested boot stick enumerates first and the SSD appears at `ud1`. Verify the aliases if you change ports or devices. With the tested disk order, `mac-boot` runs the following command.

```text
boot ud1:,\System\Library\CoreServices\BootX
```

The default is defined in [`xbox360.fs`](arch/ppc/xbox360/xbox360.fs) and is set on each startup because this target's NVRAM is RAM-only.

## Read more

[Hardware results](Documentation/xbox360/hardware-results.md) · [USB 2.0 implementation notes](Documentation/xbox360/usb2-bringup.md) · [Low-load copy and eject start fix](Documentation/xbox360/xell-low-load.md) · [Fork change record](Documentation/xbox360/changes.md) · [Companion drivers: state of the whole project](https://github.com/blub3/osx360-drivers)

## Credits and license

Credit goes to the [OpenBIOS contributors](https://github.com/openbios/openbios) for the firmware and the [OSX360 contributors](https://github.com/osx360/openbios) for the Xbox 360 port and Mac OS X boot support. The original Git history and copyright notices are retained. The top-level [COPYING](COPYING) contains GPL version 2. Source headers and component licenses also apply. [Credits and license inventory](Documentation/xbox360/credits-and-licensing.md) · [Fork change record](Documentation/xbox360/changes.md) The SMP findings on this firmware were made by [blub3](https://github.com/blub3) together with Claude.
