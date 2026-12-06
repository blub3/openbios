# Settings that reach Tiger (FW-1, FW-2): study and a first candidate

State: 2026-12-06. Branch `claude/boot-settings`, cut from
`codex/usb2-ssd-boot` at `bcbf8fd`. Written by the `firmware` thread in the
host lane: nothing was run on the console for it.

Marks: **[read]** in the source named (this repository at `bcbf8fd`, or
`osx360-drivers` at `origin/main` `94e63e8`); **[read, web]** in a public
source saved on 2026-12-06 at a fixed tag or commit and read with its line
numbers (section 5);
**[record]** measured on the console, file named (under
`osx360/session-baseline/` unless said); **[guess]** none of these.

## 1. What happens today

### The chain

XeLL starts the firmware. The firmware's `boot-command` is
`xbox360-autoboot`, which waits 5 s for a key and then runs `mac-boot`:
`boot ud1:,\System\Library\CoreServices\BootX` (`arch/ppc/xbox360/xbox360.fs`,
lines 97 to 129) [read]. The firmware loads BootX and patches it in memory
(`context.c` line 153, `macosx/bootx.c`) [read]. BootX loads the kernel,
builds the kernel's `boot_args` structure and the flattened device tree,
and calls the client interface's `quiesce`; there the firmware reads the
driver archive from the stick into memory and fixes the memory banks
(`methods.c` line 121, `macosx/macosx.c`) [read]. Then the kernel runs.

### The firmware's NVRAM

- The NVRAM is 2048 bytes of RAM, `static char nvram[2048]` in
  `arch/ppc/xbox360/xbox360.c` (lines 80 to 103); `arch_nvram_get` and
  `arch_nvram_put` copy it [read]. It is in `.bss`, so it is zero at every
  start. Nothing fills it from anywhere.
- `packages/nvram.c` (lines 184 to 212) reads it at start, finds no valid
  partition, prints "nvram error detected, zapping pram" and runs
  `set-defaults` [read; the line on the screen was not looked for in the
  photos].
- Every setting is a property of `/options`: the setting's word reads the
  property, `$setenv` writes it (`forth/admin/nvram.fs`, lines 38 to 56 and
  171 to 186) [read]. The defaults (same file, lines 302 to 370): `boot-args`
  empty, `boot-file` empty, `boot-device` `disk`, `boot-command` `boot`,
  `auto-boot?` false [read]. `xbox360.fs` sets `boot-command` to
  `xbox360-autoboot` and `auto-boot?` to true on every start (lines 124 to
  129, a `DIAG-initializer`, which runs after the defaults and just before
  `boot-command` is evaluated: `forth/system/main.fs`, lines 33 to 59)
  [read].

### What each step reads

| Setting | Who reads it | What happens on this machine |
| --- | --- | --- |
| `boot-device` | `arch_of_init` (`init.c`, lines 857 to 880): if it is `disk`, writes the `tbxi` search list into the property | Not used by the autoboot, which names the disk and the file itself (`mac-boot`) [read]. BootX takes the kernel from the boot device when `/chosen` `bootargs` is empty (`GetBootPaths`, `main.c` lines 1282 to 1299) [read, web: BootX-81]; the capture shows `bootpath` and `rootpath` on `usb@4,1/disk@2:10` [record: `2026-12-06-eject-fix/sheet-F1-GDVFIX-eject/devicetree-full.txt`, lines 329 and 335] |
| `boot-file` | the `boot` word copies it into `/chosen` `bootargs` (`forth/admin/userboot.fs`, lines 6 to 11) [read]. BootX reads `/chosen` `bootargs` as the **kernel's file** if it is not empty (`main.c` lines 1281 to 1287) [read, web: BootX-81] | `"bootargs" = <00>`: empty [record: the same capture, line 339], so BootX takes the kernel from the boot device. Never put arguments there |
| `boot-args` | the firmware itself: `bootx_check_verbose_bootargs` (`macosx/bootx.c`, lines 22 to 68) patches BootX into its verbose mode when an `s` or a `v` appears **anywhere** in the value (lines 41 to 56: the test does not depend on `dash`) [read]; see "A fault in the base" below. BootX (`SetUpBootArgs`, `main.c` line 829): reads `/options` `boot-args` only on an Open Firmware 3 or later (lines 872 to 892; the version comes from `/openprom` `model`, lines 1122 to 1168, and the firmware's is `OpenFirmware 3`: `forth/device/tree.fs` line 32 [read], the capture's line 792 [record]), at most 239 bytes (`char ofBootArgs[240]`, line 836); an `s` or `v` inside a word that begins with `-` makes it a text start (lines 894 to 930, `graphicsBoot = 0`, passed on as `Video.v_display`, line 999); it builds the kernel's line as `sprintf(args->CommandLine, "%s%s", keyStr, ofBootArgs)` (line 945): the text unchanged, after `-s`, `-v`, `-x` for keys held at start (lines 860 to 866 and 932 to 943) [read, web: BootX-81] | Empty on every start: nothing sets it [read]. So the kernel's command line is empty unless a key is held [inference from both; no record shows it] |
| the kernel's command line | `boot_args.CommandLine`, 256 bytes with the end zero (`macosx/boot_args.h`, line 66) [read]; `PE_boot_args` and `PE_parse_boot_arg` (`MacPPCKernelSDK` `pexpert/pexpert.h`, lines 243 to 252) [read]. The console runs `xnu-792.24.17` [record: `IOKitBuildVersion` in `2026-12-05-xell-low-load/ref-gpudev/devicetree.txt`]. Its `pexpert/gen/bootargs.c`: `PE_parse_boot_arg` is `PE_parse_boot_argn(name, ptr, -1)` (lines 31 to 37); a word that begins with `-` is a flag and matches only the whole name **with its dash** (lines 61 to 81); **a bare word without `-` or `=` is skipped** (lines 69 and 70); for `name=value` (lines 83 to 110) `getval` (lines 163 to 229) gives a number, or else the value is copied as a string **without a bound** (lines 105 and 106, `argstrcpy`, lines 132 to 145) [read, web]. There is no `kern.bootargs` in its `bsd/kern/kern_sysctl.c` (no name with `bootargs` in the file) [read, web] | See the drivers below |

### The drivers already read the command line

`osx360-drivers` `include/XenonCommon.hpp` (line 99) has
`checkKernelArgument(name)`, which is `PE_parse_boot_arg` [read]. It is used:

- by `XenonDeclareLogFunctions`: every class that declares it turns its
  debug lines on with `-xe<name>dbg` (line 163, the name passed with its
  dash, so it matches). Names in use: `auddev`, `audeng`, `xenosctrl`,
  `eth`, `pci`, `ic`, `cpu`, `pe`, `dvd`, `sata`, `smc` [read]. Five of
  them (`-xesmcdbg`, `-xesatadbg`, `-xedvddbg`, `-xeauddevdbg`,
  `-xexenosctrldbg`) hold an `s` or a `v`: BootX makes any start with one
  of them a text start (above);
- by the platform driver for three switches, each **or** its personality
  key: `xe_pmapstats` / `XenonPmapStats`, `xe_pmapfast` /
  `XenonPmapFastScan`, `xe_pmapflush` / `XenonPmapFlushPatch`
  (`XenonPlatform/src/PE/XenonPE_Patcher.cpp`, lines 787, 799, 811) [read].

`checkKernelArgument` passes `int val[16]` (64 bytes, line 100). For a
name it asks for, a value that is not a number is copied into it without a
bound (`bootargs.c` lines 105 and 106): `xe_pmapstats=` with 64 or more
letters would write past it on the driver's stack. The settings slot allows
values of up to 127 characters, so **a switch's value must be a number**
(`xe_pmapstats=1`); the tool does not check that (it does not know which
names a driver reads).

So `PE_parse_boot_arg` is imported already by the platform driver in the
booting archive [read in the source; the import list of the built
`XenonPlatform` in `XGDV.MKE` was not checked]. A driver that reads a
kernel argument needs no new kernel import (`osx360/CLAUDE.md`, section 12).
All other switches are personality keys only: `XenonSMPDeferStart`,
`XenonSMPIdleLow`, `XenonParkLowPriority` (`XenonPE.cpp`),
`XenonPanicScreen`, `XenonGPUHeap`, `XenonGPUInterrupt` (`XenonPE_Panic.cpp`),
`XenonPmapFlushCheckOnly`, `XenonPmapFlushNoEntry` (`XenonPE_Patcher.cpp`),
`XenonAudioInterrupt`, `XenonAudioTestKnobs` (`XenonAudioDevice.cpp`), and
the probes' keys [read].

### `/options` under Tiger

The node is an `IODTNVRAM` [record: the same capture, line 11]. `ioreg -l`
stops there with "can't obtain properties" [record:
`osx360-drivers/docs/platform-log.md`, line 669]. The console has no NVRAM
controller [record: `platform-log.md` line 36,
`docs/gpu-panic-and-interrupts.md` line 13]. Without a controller Tiger's
`IODTNVRAM` never builds its dictionary: `initOFVariables` (line 597) runs
only from `registerNVRAMController` (lines 62 to 74 and 200), and
`serializeProperties` (line 224), `getProperty` (line 262) and
`setProperty` (line 295) return at once when the dictionary is missing
[read, web: `iokit/Kernel/IONVRAM.cpp`, the same file at `xnu-792.24.17`
and `xnu-792.25.20`]. So `nvram boot-args` shows
nothing of the firmware's `/options`, and `ioreg -l` stopping there fits
`serializeProperties` failing [inference].

### XeLL's argument block

XeLL writes libxenon's `struct __argv` at `e_entry + 8` of the file it
starts (libxenon `elf.c` lines 181 to 187) [read, web; modelled in
`tests/xbox360-xell-load-test.py`, lines 54 and 158 to 161]; the strings
stay at `0x93FC0000` (`ELF_ARGV_BEGIN`, line 46). For an ELF from
`kboot.conf` the only argument is the file's name. The text after the
file's path in a `kboot.conf` entry goes elsewhere [read, web, XeLL-Reloaded
and libxenon `master`, commits in section 5]:

1. `kbootconf.c` lines 263 to 310 split it at spaces, take out `root=` and
   `initrd=`, and join the rest with single spaces;
2. lines 523 and 524: `kernel_build_cmdline` (`elf.c` lines 670 to 682)
   makes it the command line, at most 254 characters (line 28);
3. `file.c` lines 61 to 87: **every** ELF is started by
   `elf_runWithDeviceTree`, which copies XeLL's device tree to
   `0x85FE0000` (physical `0x05FE0000`, 64 KB; `elf.c` lines 26, 27, 497
   and 499) and sets `/chosen` `bootargs` to that line when it is not empty
   (lines 505 to 513);
4. the main thread enters the file with **r3 = the device tree's physical
   address** and r4 = the entry (`elf.c` line 191; `elf_run.S` lines 58 to
   61 and 112 to 128).

The firmware has `nop; b 1b` and padding at `e_entry + 8` (`start.S`,
lines 103 to 107) and copies the block along with its image. Its third
instruction overwrites r3 (`start.S` line 197, `mfmsr r3`); it keeps only
r4 (line 201, `mr r10, r4`). So it reads neither the block nor XeLL's
device tree, and the tree's address is gone after two instructions [read].

### Where the chain drops the command line

It does not drop it: it never has one. Every step from `/options`
`boot-args` to the kernel exists and is used by real Macs; on this machine
the first step is always empty, because the NVRAM is zero at every start and
no other source sets it [read]. The only way today is by hand: a key within
5 s cancels the autoboot, then `setenv boot-args -v` and `mac-boot` at the
firmware's prompt (`xbox360.fs`, lines 105 to 122; `nvram.fs`, line 188)
[read; not recorded as tried on the console].

### Read and measured

| Claim | Kind |
| --- | --- |
| The NVRAM is zero at every start, `boot-args` empty, nothing sets it | read |
| `/chosen` `bootargs` empty | record |
| BootX copies `boot-args` unchanged into the kernel's command line | read, web (BootX-81, `main.c` lines 889 to 891 and 945; the console's BootX version not read) |
| BootX reads `boot-args` because the firmware says `OpenFirmware 3` | read (both sides), record (the model in the capture) |
| A value with `s` or `v` anywhere gives a verbose start through the firmware's own check | read (`macosx/bootx.c` lines 41 to 56) |
| The kernel's parser: flags with their dash, `name=value`, bare words skipped, strings copied without bound | read, web (`xnu-792.24.17`, the console's) |
| The kernel's command line is empty today | inference (not looked at; no `kern.bootargs` on Tiger) |
| The drivers already parse the command line (`-xe<name>dbg`, three platform switches) | read |
| `PE_parse_boot_arg` already imported by `XenonPlatform` | read in the source, not in the built archive |
| `/options` is an `IODTNVRAM` that `ioreg -l` cannot read | record |

## 2. The ways to keep settings

The rule for all of them: a missing, empty or malformed setting gives
exactly today's boot, and the stick's default (`GDVFIX.ELF`, built from
`bcbf8fd`) is not touched.

| Way | What it needs | What can go wrong | A change of a setting costs |
| --- | --- | --- | --- |
| **A. A text file on the stick, read at every start** | A file read before `boot` (the firmware reads the driver archive from the stick the same way, `macosx.c` lines 140 to 186, but only at `quiesce`); a parser | A file left from a test changes every later boot, the default's too, unless the default firmware does not read it. One file for all threads: whose is it. A read that fails or hangs on the stick before the boot. A file half written by Tiger (the stick is mounted there) or by the PC. A wrong value from a typo is applied at once | Editing a text file on the stick (still a stick change, by the holder) |
| **B. A line in `kboot.conf`** | The firmware reading `/chosen` `bootargs` from the flattened device tree XeLL hands over. XeLL-Reloaded's `master` puts the text after the ELF's path there, copies the tree to physical `0x05FE0000` and passes its address in r3 [read, web; section 1, "XeLL's argument block"]. Needed: the entry code saves r3 before its third instruction (`start.S` line 197), checks that it points at a device tree (its magic word), and reads `/chosen` `bootargs` before anything writes over `0x05FE0000`; the low-load copy keeps the same entry. Not known: whether the XeLL in the console's flash (older, `Documentation/xbox360/xell-low-load.md`) does the same: an older XeLL may pass something else in r3, so the check of the magic word is the safety rule | `kboot.conf` is the one file every start depends on: a line XeLL's parser does not take could break the menu for all entries. The parser takes out `root=` and `initrd=` and joins the rest with single spaces | A new entry in `kboot.conf` (stick change) |
| **C. Bytes in the firmware file, set by a tool** | A fixed slot in the file's data, found by a tag, written by a tool on the PC as the archive name is today (`firmware-builds/tools/xbox360-profile-elf.py`); the same rules checked by the tool and at start | A slot the tool did not check (a hand-edited file): the start checks it again and ignores it. One more firmware copy per combination of settings | A new copy of the firmware file (seconds, on the PC) and its `kboot.conf` entry (stick change) |
| C2. A whole NVRAM image in the file (the standard path: `nvram-load-configs`) | The 2048 bytes moved from `.bss` to the file, a CHRP partition with checksums written by a tool | `nvram-load-configs` takes any name (`nvram.fs` line 243, "no len checking"; unknown names become new settings), so an image could set `boot-command` or `auto-boot?` and stop the autoboot | As C |

What all of them save: the driver archive. Today a switch is a new archive
(the composition rule, Tiger's `mkextunpack` and link check on the G5), a
firmware copy that names it, and a stick change. With any of A to C a switch
that a driver reads from the command line needs only the default archive
(`XGDV.MKE`).

**Recommendation: C now.** It has no read at start, no parser of anything
written on the stick, and no new file every thread shares. The default
firmware carries an empty slot and does exactly what the base does; a test
copy carries its settings, checked on the PC before staging and again at
start. A switch test becomes: a copy of the default firmware with
`boot-args` set, one `kboot.conf` entry, the default archive.

**A later, on C's slot,** for FW-1 ("settings that stay") and FW-3 (Tiger
writes settings): the slot names a settings file, so only a firmware copy
that names one ever reads a file, and the stick's default never does. That
needs the read before `boot` and a decision on who owns the file; it should
follow a passed console test of C.

**B later, if one firmware file for every case is wanted.** XeLL-Reloaded
does pass the text (as `/chosen` `bootargs` of its device tree, its address
in r3), so B is the only way in which one firmware file serves every case.
It needs a change in the firmware's first instructions, the flash XeLL's
behaviour known, and its failure touches every entry in `kboot.conf`.

## 3. The candidate (way C)

**The slot.** `arch/ppc/xbox360/settings.c` holds 256 bytes: the tag
`OSX360-SETTINGS` and its zero (16 bytes), then 240 bytes of text, zero as
built. It is in a section of its own, `.data.xbox360_settings`, which the
link script places after every `.data`: after the Forth dictionary and the
rest of the firmware's data, so it moves none of them. The apply step's
once-only flag is there too, so `.bss` and the heap (`_end`) do not move
either. A first version was linked by its place in the archive and took
1584 bytes of code; built beside `bcbf8fd` it moved the dictionary by 256
bytes and everything after `.text` by `0x1000`. The present one (1116
bytes) leaves the layout as it was (section 4).

**The text.** Lines `name=value`, separated by a newline; the last may end
in one. The only name is `boot-args`. Its value: 1 to 127 characters from
`A-Z a-z 0-9` and ` -_=.,:/`, no space at either end, no two spaces
together. Anything else refuses the whole slot: an empty line, a line
without `=`, a name not known or given twice, a byte outside printable
ASCII (a carriage return, a tab, UTF-8), a text without its zero, or a
byte that is not zero after it. A refused slot sets nothing.

**The tool.** `utils/xbox360-settings.py set SOURCE OUTPUT
--boot-args="VALUE"` copies a firmware file (as built, low-load, or a
profile copy) and writes `boot-args=VALUE` into its slot. It refuses what
the firmware would refuse, a source whose slot is not empty, a file with no
slot or two, and an output that exists. `show FILE` prints the text and
what the firmware will do with it.

**At start.** The platform boot function (`boot` in `main.c`, run by the
`boot` word just before BootX is loaded) calls `xbox360_settings_apply`
once. It reads the slot, checks it with the same rules, and:

| The slot | What it does |
| --- | --- |
| empty (as built) | nothing: no lookup, no property, no line on the screen |
| accepted, `/options` `boot-args` empty | sets `/options` `boot-args` to the value; screen line `Settings: boot-args VALUE`; `/chosen` `xbox360-settings` = `boot-args VALUE` |
| accepted, but a value was typed at the prompt before `mac-boot` | keeps the typed value; `/chosen` `xbox360-settings` = `kept the prompt's boot-args` |
| refused | sets no `boot-args`; screen line and `/chosen` `xbox360-settings` = `ignored: REASON` |

`/options` `boot-args` is where the firmware's BootX patch looks for `s`
and `v` (`macosx/bootx.c`; any `s` or `v` counts, see below) and where BootX
takes the kernel's command line from (`SetUpBootArgs`, unchanged, at most
239 bytes) [read, web: BootX-81; section 5]. `$setenv` does the same with the property
(`forth/admin/nvram.fs`, lines 171 to 186); the apply step sets the
property directly, so no Forth word can abort it.

**Not changed:** the stick's default (`GDVFIX.ELF`, built from `bcbf8fd`,
has no slot), the driver archives, `kboot.conf`, and every firmware path
when the slot is empty.

**Base.** Cut from `codex/usb2-ssd-boot` (`bcbf8fd`), not from the compare
fix (`claude/hash-page-compare`): the two change different files and are
tested apart. Merged together, the workflow file has two added lines next
to each other (one merge conflict to resolve by keeping both), and `.text`
then ends 116 bytes before its page.

**A fault in the base, found on the way (not changed here).**
`bootx_check_verbose_bootargs` (`macosx/bootx.c`, lines 22 to 68) copies
BootX's loop (`main.c` lines 894 to 930) but tests for `s` and `v` outside
the `if (dash)` (lines 50 to 56): any `s` or `v` in `boot-args` makes the
firmware patch BootX into its verbose start. Until now `boot-args` was
always empty, so it never mattered. With settings it does: `xe_pmapstats=1`
or `rd=/dev/disk1s3` would give a verbose start, and a verbose start sets
`Video.v_display` to 0 for the kernel and the drivers (BootX line 999),
which is not the start being tested. The fix is to test the two letters
only inside the `if (dash)`, as BootX does: a change of its own, with a
console test of its own (the boot with `boot-args` empty is the same before
and after it). Until then, test values hold no `s` and no `v` unless the
verbose start is wanted: the console test uses `-xecpudbg fw_mark=1`.

## 4. Checks on the host

`tests/xbox360-settings-test.py` compiles `settings.c` for the host as it
is, with stand-ins for `find_dev`, `get_property`, `set_property` and
`printk`, under `-Wall -Wextra -Werror` and the address and undefined
behaviour sanitizers:

- 51 fixed slots with their expected result (accepted values, every kind of
  refusal, each of the 16 tag bytes changed); the C parser and the tool
  agree on all;
- 20000 random slots (seed `20261206`): C and the tool agree on every one;
  every accepted value keeps the rules; a refused slot leaves the value
  empty. It found two faults in the first version: the parser kept the
  first line's value when a later line was refused, and the tool read
  `--boot-args -v` as an option (now `--boot-args=-v`);
- the apply step: an empty slot makes no call at all; an accepted slot sets
  `/options` and `/chosen` once (a second call does nothing); a typed value
  is kept; a refused slot, a damaged tag and a missing `/options` set no
  `boot-args` and record why;
- the tool on a made-up ELF: only the text area changes; it refuses a set
  slot, two slots, no slot, a file that is not a PowerPC ELF, an existing
  output, and ten values;
- with a built firmware file as argument: one slot, empty; a copy with
  `boot-args` differs from it only in the text area.

The workflow runs it without and with the release build.

**The build** (`osx360/firmware-builds/settings-30960e7-local/README.md`):
built in the workflow's image beside `bcbf8fd`; 105 of 106 objects
identical, `main.o` changed, `settings.o` new; the dictionary file and all
other libraries identical. In the firmware file the dictionary
(`0x07E500AC`, 393216 bytes) is byte for byte the base's, `.bss` and `_end`
are the base's, and every section starts where it did. Moved: code after
`main.o` and after `settings.o`, read-only data after `settings.o`'s, and
the 60 bytes of small data after `.data` (`__context` and 15 others), each
by a fixed amount; two words of the vector code refer to two of them. None
of these addresses is in the device tree that Tiger gets [record: in the
capture of a `GDVFIX.ELF` start,
`osx360/session-baseline/2026-12-06-eject-fix/sheet-F1-GDVFIX-eject/devicetree-full.txt`,
every value inside the firmware's image is a node handle in the dictionary
(31 values), the others lie above `_end`, in the heap]. The local build
of `bcbf8fd` equals the tested `GDVFIX.ELF` firmware but for 6 date bytes.

## 5. What was read on the web, and what is still not known

On the owner's terms of 12:24 ("Yes, same terms"; `osx360/CLAUDE.md`,
section 8): public source only, nothing run.

**First reading (before 12:50), no file saved:** the tags pages of
`apple-oss-distributions/BootX` (newest tag BootX-81, 2007) and
`apple-oss-distributions/xnu`; `bootx.tproj/sl.subproj/main.c` at `BootX-81`
and on `main`; at `xnu-792.25.20` `pexpert/gen/bootargs.c`,
`bsd/kern/kern_sysctl.c`, `pexpert/ppc/pe_init.c`, `iokit/Kernel/IONVRAM.cpp`;
libxenon's `libxenon/drivers/elf/elf.c` and XeLL-Reloaded's folder lists of
`source`, `source/lv1`, `source/lv2`, `source/lv2/kboot`, its
`source/lv2/kboot/kbootconf.c` and `source/lv2/file.c` (both on `master`).
That reading showed no line numbers, and `xnu-792.25.20` is not the
console's kernel.

**Second reading (12:56 to 13:01): the files saved, at a fixed tag or
commit, and read with line numbers** by `python3 -I` (never run), in a
folder of their own outside every repository
(`/tmp/claude-1000/s/970994538737/scratchpad/web-sources-2026-12-06/`, a
scratch folder of this session that may be cleared; the addresses below
give the same bytes again):

| File | Address | SHA-256 (first 16) |
| --- | --- | --- |
| BootX `main.c` | `https://raw.githubusercontent.com/apple-oss-distributions/BootX/BootX-81/bootx.tproj/sl.subproj/main.c` | `5c3862bd730f097c` |
| `bootargs.c` | `https://raw.githubusercontent.com/apple-oss-distributions/xnu/xnu-792.24.17/pexpert/gen/bootargs.c` | `133927ee94024706` |
| `kern_sysctl.c` | `.../xnu/xnu-792.24.17/bsd/kern/kern_sysctl.c` | `c39f3db4c4f15661` |
| `IONVRAM.cpp` | `.../xnu/xnu-792.24.17/iokit/Kernel/IONVRAM.cpp` | `7dc98ba55e069e53` |
| `pe_init.c` | `.../xnu/xnu-792.24.17/pexpert/ppc/pe_init.c` | `85a30056a5fcbe08` |
| the same four at `xnu-792.25.20` | `.../xnu/xnu-792.25.20/...` | for the comparison |
| libxenon `elf.c` | `https://raw.githubusercontent.com/Free60Project/libxenon/6be28d945d6a26919ec451db62c2b23bda0cd6a4/libxenon/drivers/elf/elf.c` (`master` on 2026-12-06) | `4effe76747944b71` |
| libxenon `elf_run.S` | the same commit, `libxenon/drivers/elf/elf_run.S` | `03761152362e0b82` |
| XeLL `kbootconf.c` | `https://raw.githubusercontent.com/Free60Project/xell-reloaded/b1bb00b51df8ec3da7aa18bafdd52b46a3306225/source/lv2/kboot/kbootconf.c` (`master` on 2026-12-06) | `9bbb0a4a49aab239` |
| XeLL `file.c` | the same commit, `source/lv2/file.c` | `f54fb94629fdfbfd` |

`xnu-792.24.17` against `xnu-792.25.20`: `IONVRAM.cpp` is the same file;
`bootargs.c` is the same in lines 1 to 160 (the whole parser) and differs
only in `getval`'s reading of numbers; `kern_sysctl.c` and `pe_init.c`
differ in lines that touch nothing read here. The line numbers in this
document are the console's (`xnu-792.24.17`).

Still not known:

| Question | Matters for | How to answer |
| --- | --- | --- |
| Which BootX the console runs (10.4.11's) | that BootX-81's reading applies | the console test (P8), or the BootX file's version string on the SSD (a look) |
| Where `PE_boot_args` is defined (not in `pe_init.c` or `bootargs.c`) | nothing for the test: the drivers' calls are the proof | another xnu file |
| What the XeLL in the console's flash passes in r3 | way B | its version (the screen at start), then its source |

## 6. Console test

Not run. The criteria, written before any start:
`osx360/session-baseline/2026-12-06-boot-settings/criteria.md`. Its test
values hold no `s` and no `v` but for the `-v` of the verbose start
(`-xecpudbg fw_mark=1`), because of the fault in section 3.
