# Tiger's RAM on the Xbox 360, and a third bank

Written 2026-12-26 for the branch `firmware/tiger-ram`. Not tested on the
console yet.

## In short

- The console has 512 MiB of RAM. Tiger gets 272 MiB.
- The limit is this firmware. It writes two RAM banks into the boot
  arguments after BootX has finished: 0 to 32 MiB and 256 to 496 MiB. Nothing
  in BootX or in Tiger's kernel caps the amount.
- The rest of the RAM:
  - 16 MiB for the framebuffers;
  - 127 MiB for the GPU heap and the panic record;
  - 3 MiB for this firmware;
  - 94 MiB between 32 MiB and 126 MiB that nothing uses once BootX has
    jumped to the kernel.
- The branch gives those 94 MiB to Tiger as a third bank, so Tiger gets
  366 MiB. Banks 0 and 2 stay as they were.

Each statement is marked by its evidence:

- **[V]** measured on the console (the date and what was read);
- **[S]** read in source (file and line);
- **[G]** a guess.

Line numbers are those of `codex/usb2-ssd-boot` `d77a84e` unless a branch is
named.

## The map

| Physical range | Size | Who uses it before Tiger | After Tiger has started | Evidence |
| --- | --- | --- | --- | --- |
| `0x00000000`–`0x00003FFF` | 16 KiB | exception vectors | Tiger, bank 0 | [S] `ofmem.c` 542 |
| `0x00004000`–`0x01FFFFFF` | 32 MiB | BootX's kernel image area: the kernel, the drivers archive, the boot arguments, the device tree | Tiger, bank 0 | [S] `macosx.c` 249–250; [V] `/chosen/memory-map` |
| `0x02000000`–`0x03FFFFFF` | 32 MiB | the top half of BootX's kernel image area, claimed and cleared by BootX | **unused** | [V] translation `0x00004000` + `0x03FFC000`; [S] BootX-81 `sl.h` `kImageAddr`, `kImageSize`; `main.c` `bzero` |
| `0x04000000`–`0x047FFFFF` | 8 MiB | BootX's load area | **unused** | [V] translation `0x04000000` + `0x00800000` |
| `0x04800000`–`0x04FFFFFF` | 8 MiB | nobody | **unused** | [V] `/memory` `available` |
| `0x05000000`–`0x055FFFFF` | 6 MiB | BootX: two claims of 4 and 2 MiB, probably its file system cache and its malloc zone | **unused** | [V] translations `0x05000000` + 4 MiB, `0x05400000` + 2 MiB; [G] which BootX areas these are |
| `0x05600000`–`0x07DFFFFF` | 40 MiB | nobody; XeLL's device tree copy at `0x05FE0000` during the load | **unused** | [V] `available`; [S] libxenon `elf.c` `ELF_DEVTREE_START` |
| `0x07E00000`–`0x080FFFFF` | 3 MiB | this firmware: code, data, heap, the hash table at `0x08000000`; XeLL's loader copy at `0x07F80000` during the load | **needed**: the threads Tiger does not start wait at `0x07E00060` in real mode, and XenonPlatform writes its start code there | [S] `ofmem.c` 35–47, 544; XenonPlatform `XenonSMP.cpp` 25, 225; libxenon `elf.c` `ELF_CODE_RELOC_START` |
| `0x08100000`–`0x081FFFFF` | 1 MiB | — | XenonPlatform's panic record (16 KiB of it) | [S] XenonPlatform `XenonPE_Panic.cpp` 25–29 |
| `0x08200000`–`0x0FFFFFFF` | 126 MiB | XeLL's loader buffers during the load | the GPU heap of XenosGPU | [V] `XenosGPUHeapBase` 136,314,880, `XenosGPUHeapSize` 132,120,576 (2026-12-26); [S] libxenon `elf.c` `ELF_TEMP_BEGIN`, `ELF_DATA_RELOC_START` |
| `0x10000000`–`0x1EFFFFFF` | 240 MiB | XeLL's console framebuffer at `0x1E000000` | Tiger, bank 1 | [S] `macosx.c` 251–252; libxenon `xenos.c` `FB_BASE` |
| `0x1F000000`–`0x1FFFFFFF` | 16 MiB | this firmware's framebuffer; the scanout is moved here | the framebuffers (linear, and room for the tiled scanout) | [S] `xbox360.h` 16–18; `init.c` 462, 466 |

The BootX ranges come from the device tree that Tiger shows (`ioreg`) on the
boot of 2026-12-15 [V]:

- `/memory` `available` lists `0x04800000` + 8 MiB, `0x05600000` + 40 MiB
  and `0x08100000` + 367 MiB.
- `/cpus/PowerPC,Xenon` `translations` lists `0x00004000` + `0x03FFC000`,
  `0x04000000` + 8 MiB, `0x05000000` + 4 MiB, `0x05400000` + 2 MiB, and the
  GPU's registers.

Both properties were byte-identical on four starts of 2026-12-06, through
Aurora and by the eject button [V]. BootX-81's source places its load area at
`0x04000000` with 32 MiB, its file system cache at `0x06000000` and its malloc
zone at `0x06400000` [S]. The console's BootX uses a smaller layout [V], so it
is an older version [G].

## Tiger's side

- **BootX** reads `/memory` `reg` (here one bank, 0 to 512 MiB) into the boot
  arguments' `PhysicalDRAM` [S: BootX-81 `main.c`, `SetUpBootArgs`]. This
  firmware overwrites the banks after BootX has finished [S: `macosx.c`
  249–252].
- **The number of banks.** XNU (xnu-792.25.20) takes up to 26 banks [S:
  `pexpert/ppc/boot.h`, `kMaxDRAMBanks`]. They must be in ascending order. XNU
  does not merge them; BootX does that, before this firmware's change [S:
  `osfmk/ppc/ppc_vm_init.c`].
- **What Tiger counts.** `hw.memsize` is the sum of the banks: 285,212,672
  [V: 2026-12-26 23:28]. vm_stat's free, active, inactive and wired pages add
  up to 69,632, exactly 272 MiB [V: the same look].
- **The hash table.** Its size comes from the memory rounded up to a power of
  two. 272 MiB and 366 MiB both round to 512 MiB, so the size does not change.
  It goes to the top of the highest bank that has room: bank 1 today, bank 2
  with the change, which is the same RAM [S: `osfmk/ppc/pmap.c`,
  `pmap_bootstrap`].
- **The kernel's first allocations** start in bank 0 above the kernel ("always
  in the first bank") [S: `pmap_bootstrap`]. Bank 0 does not change.
- **BAT registers:** not read for this study. The 64-bit PowerPC processors,
  the Xenon among them, have none [G].
- **The GPU heap.** XenonPlatform publishes the heap only if
  `0x08100000`–`0x0FFFFFFF` lies outside every bank Tiger gets. Otherwise it
  logs "overlaps Tiger's memory" and gives neither a heap nor a panic record
  [S: `XenonPE_Panic.cpp` 94–108]. The third bank ends at `0x07DFFFFF` and
  passes this check.

## XeLL

- **XeLL's ELF loader** (libxenon `master`, `drivers/elf/elf.c`; the
  commit was not recorded):
  - It copies its own code to `0x07F80000`.
  - It builds the image at `0x08000000` and copies the file to `0x0DFE0000`.
  - It writes the device tree for Linux to `0x05FE0000`.
  - It holds hardware threads 1 to 5 in the copied code, then releases them
    to the image's entry + `0x60`. Nothing of XeLL keeps running [S].
  - The two XeLL builds this console runs were not read [G: that they do
    the same].
- **XeLL's console framebuffer** is at `0x1E000000` [S: `xenos.c`]. This
  firmware moves the scanout to `0x1F000000` [S: `init.c` 462].
- **The GPU after an Aurora start.** The command processor's registers hold
  addresses at `0x01B7A000`–`0x01B7C03E` and `0x1FFD7000`: the ring, the read
  pointer's write-back, the scratch registers and the pixel shader event.
  After an eject start they are 0 [V: the firmware's GPU record at handover,
  2026-12-06]. All of these lie in bank 0 or in the framebuffers, none in the
  third bank.

## The change

```
PhysicalDRAM[0] = 0x00000000, 0x02000000   //  32 MiB, as before
PhysicalDRAM[1] = 0x02000000, 0x05E00000   //  94 MiB, new
PhysicalDRAM[2] = 0x10000000, 0x0F000000   // 240 MiB, before bank 1
```

`arch/ppc/xbox360/macosx/macosx.c` on `firmware/tiger-ram` (lines 246–260).

Expected on the console:

- `hw.memsize` 383,778,816 (366 MiB);
- 93,696 pages in vm_stat;
- the GPU heap published as before.

A pinned-minute build of `d77a84e` gives the default's firmware file
byte for byte. The branch's build differs from it in:

- `macosx_patch`: 3 more instructions;
- the code after it, which moves by 12 bytes;
- the words that point at the moved code.

## Risks

1. **Something writes into the new range after Tiger has started.** None was
   found in this firmware, XeLL's loader, the drivers' sources (every branch
   of `osx360-drivers` on 2026-12-26), or the GPU's addresses after either
   start. Not excluded: a DMA engine that Microsoft's dashboard leaves running
   on the Aurora route [G]. So the test has an Aurora start too.
2. **The port's first commit says of bank 0:** "This reduces freezes, but
   they still may occur" (2026-06-29). The cause was not written down.
   Bank 0 is left as it is [G: these may be the hangs found later with
   processor 0's second thread].
3. **Banks 0 and 1 touch without being merged.** Real Macs pass merged
   banks. XNU's code accepts ascending banks, but this input is untested
   [G]. If it fails, the next candidate is one bank 0 of 126 MiB.

Not given to Tiger:

- **The GPU heap:** XenosGPU uses it. It could shrink later if the GPU needs
  less, and the freed part would become a fourth bank.
- **The firmware's 3 MiB:** the waiting threads need them.
- **The framebuffers.**

## The test

`utils/xbox360-ram-touch.c` writes a pattern into N MiB and reads it back. It
also reports the pageouts. It was built and checked on a G5, including a copy
that spoils one word on purpose.

The console test:

- **The default file stays.** A test entry of its own loads the default's
  drivers archive.
- **Checks on each start:** `hw.memsize`, the vm_stat page count, the GPU
  heap, the health check (SSH, the desktop, Ethernet, audio, the GPU suite),
  and a pattern of a size that does not fit into 272 MiB.
- **The same checks on the default first**, as the reference.
- **Two starts:** one by the eject button and one through Aurora.
