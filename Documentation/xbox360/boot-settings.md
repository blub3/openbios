# Settings that reach Tiger (FW-1, FW-2): study and a first candidate

State: 2026-12-06. Branch `claude/boot-settings`, cut from
`codex/usb2-ssd-boot` at `bcbf8fd`. Written by the `firmware` thread in the
host lane: nothing was run on the console for it.

Marks: **[read]** in the source named (this repository at `bcbf8fd`, or
`osx360-drivers` at `origin/main` `94e63e8`); **[read, web]** in a public
source read on 2026-12-06 (the pages are listed in section 5);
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
| `boot-device` | `arch_of_init` (`init.c`, lines 857 to 880): if it is `disk`, writes the `tbxi` search list into the property | Not used by the autoboot, which names the disk and the file itself (`mac-boot`) [read]. BootX takes the kernel from the boot device when `/chosen` `bootargs` is empty (`GetBootPaths`) [read, web: BootX-81]; the capture shows `bootpath` and `rootpath` on `usb@4,1/disk@2:10` [record: `2026-12-06-eject-fix/sheet-F1-GDVFIX-eject/devicetree-full.txt`, lines 329 and 335] |
| `boot-file` | the `boot` word copies it into `/chosen` `bootargs` (`forth/admin/userboot.fs`, lines 6 to 11) [read]. BootX reads `/chosen` `bootargs` as the **kernel's file** if it is not empty (`GetBootPaths`) [read, web: BootX-81] | `"bootargs" = <00>`: empty [record: the same capture, line 339], so BootX takes the kernel from the boot device. Never put arguments there |
| `boot-args` | the firmware itself: `bootx_check_verbose_bootargs` (`macosx/bootx.c`, lines 21 to 68) patches BootX into its verbose mode when the value holds `-v` or `-s` [read]. BootX (`SetUpBootArgs`): reads `/options` `boot-args`, at most 239 bytes (`char ofBootArgs[240]`), and builds the kernel's line as `sprintf(args->CommandLine, "%s%s", keyStr, ofBootArgs)`: the text unchanged, after `-s`, `-v`, `-x` for keys held at start (Command-S, Command-V, Shift) [read, web: BootX-81] | Empty on every start: nothing sets it [read]. So the kernel's command line is empty unless a key is held [inference from both; no record shows it] |
| the kernel's command line | `boot_args.CommandLine`, 256 bytes with the end zero (`macosx/boot_args.h`, line 66) [read]; `PE_boot_args` and `PE_parse_boot_arg` (`MacPPCKernelSDK` `pexpert/pexpert.h`, lines 243 to 252) [read]. `PE_parse_boot_arg` finds `-name` (a flag) and `name=value`; **a bare word without `-` or `=` is skipped** [read, web: xnu-792.25.20 `pexpert/gen/bootargs.c`]. There is no `kern.bootargs` in Tiger's `kern_sysctl.c` [read, web] | See the drivers below |

### The drivers already read the command line

`osx360-drivers` `include/XenonCommon.hpp` (line 99) has
`checkKernelArgument(name)`, which is `PE_parse_boot_arg` [read]. It is used:

- by `XenonDeclareLogFunctions`: every class that declares it turns its
  debug lines on with `-xe<name>dbg` (line 163). Names in use: `auddev`,
  `audeng`, `xenosctrl`, `eth`, `pci`, `ic`, `cpu`, `pe`, `dvd`, `sata`,
  `smc` [read];
- by the platform driver for three switches, each **or** its personality
  key: `xe_pmapstats` / `XenonPmapStats`, `xe_pmapfast` /
  `XenonPmapFastScan`, `xe_pmapflush` / `XenonPmapFlushPatch`
  (`XenonPlatform/src/PE/XenonPE_Patcher.cpp`, lines 787, 799, 811) [read].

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
`IODTNVRAM` never builds its dictionary: `initOFVariables` runs only from
`registerNVRAMController`, and `getProperty`, `setProperty` and
`serializeProperties` return at once when the dictionary is missing [read,
web: xnu-792.25.20 `iokit/Kernel/IONVRAM.cpp`]. So `nvram boot-args` shows
nothing of the firmware's `/options`, and `ioreg -l` stopping there fits
`serializeProperties` failing [inference].

### XeLL's argument block

XeLL writes libxenon's `struct __argv` at `e_entry + 8` of the file it
starts [read by the project earlier and modelled in
`tests/xbox360-xell-load-test.py`, lines 54 and 158 to 161]; the strings
stay at `0x93FC0000` (`ELF_ARGV_BEGIN`) [read, web: libxenon `elf.c`]. For
an ELF from `kboot.conf` the only argument is the file's name
(`try_load_file`). The text after the file's path in a `kboot.conf` entry
goes elsewhere: `kernel_build_cmdline` makes it `bootargs` in `/chosen` of
the flattened device tree that XeLL hands to the ELF
(`elf_runWithDeviceTree`) [read, web: XeLL-Reloaded `master`
`source/lv2/kboot/kbootconf.c`, `source/lv2/file.c`; libxenon `elf.c`].
The firmware has `nop; b 1b` and padding at `e_entry + 8` (`start.S`,
lines 103 to 107), copies the block along with its image, and reads neither
the block nor XeLL's device tree [read].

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
| BootX copies `boot-args` unchanged into the kernel's command line | read, web (BootX-81; the console's BootX version not read) |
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
| **B. A line in `kboot.conf`** | The firmware reading `/chosen` `bootargs` from the flattened device tree XeLL hands over: XeLL-Reloaded's `master` puts the text after the ELF's path there [read, web]. Not read: where that tree lies and whether its address is passed in a register; whether the XeLL in the flash (older, `Documentation/xbox360/xell-low-load.md`) does the same; whether the tree survives until the firmware reads it (the firmware's heap starts at `0x07EDE000`) | `kboot.conf` is the one file every start depends on: a line XeLL's parser does not take could break the menu for all entries. The parser takes out `root=` and `initrd=` and joins the rest with single spaces | A new entry in `kboot.conf` (stick change) |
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
does pass the text (as `/chosen` `bootargs` of its device tree), so B is
the only way in which one firmware file serves every case; it needs the
open points in its row read first, and its failure touches every entry in
`kboot.conf`.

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

`/options` `boot-args` is where the firmware's BootX patch reads `-v` and
`-s` (`macosx/bootx.c`) and where BootX takes the kernel's command line from
(`SetUpBootArgs`, unchanged, at most 239 bytes) [read, web: BootX-81; section 5]. `$setenv` does the same with the property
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

Read on 2026-12-06 (the owner's "Yes, same terms", 12:24), no file saved:

- `https://github.com/apple-oss-distributions/BootX/tags` (newest tag
  BootX-81, 2007) and `bootx.tproj/sl.subproj/main.c` at `BootX-81` and on
  `main` (raw.githubusercontent.com; the last fifth of the file was not read
  word for word, the parts quoted above were);
- `https://github.com/apple-oss-distributions/xnu/tags`, and at tag
  `xnu-792.25.20` (raw.githubusercontent.com): `pexpert/gen/bootargs.c`,
  `bsd/kern/kern_sysctl.c`, `pexpert/ppc/pe_init.c`,
  `iokit/Kernel/IONVRAM.cpp`;
- `https://raw.githubusercontent.com/Free60Project/libxenon/master/libxenon/drivers/elf/elf.c`;
- XeLL-Reloaded on GitHub (`Free60Project/xell-reloaded`, `master`): the
  folder lists of `source`, `source/lv1`, `source/lv2`, `source/lv2/kboot`,
  and `source/lv2/kboot/kbootconf.c`, `source/lv2/file.c`.

Still not known:

| Question | Matters for | How to answer |
| --- | --- | --- |
| Which BootX the console runs (10.4.11's) | that BootX-81's reading applies | the console test (P8), or the BootX file's version string on the SSD |
| What `PE_boot_args` returns (not in `pe_init.c` or `bootargs.c`) | nothing for the test: the drivers' calls are the proof | another xnu file |
| Where XeLL's device tree lies, whether its address is in a register, and what the XeLL in the flash does | way B | libxenon `elf.c` (`ELF_DEVTREE_START`, `elf_runWithDeviceTree`) read whole; the flash XeLL's version |

## 6. Console test

Not run. The criteria, written before any start:
`osx360/session-baseline/2026-12-06-boot-settings/criteria.md`.
