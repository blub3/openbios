#!/usr/bin/env python3
"""Make an Xbox 360 OpenBIOS ELF that every XeLL can load.

The firmware is linked for, and runs at, 0x07E00000. XeLL builds from libxenon
commit cddbd6d (October 2026) on refuse an ELF whose image ends at or above
0x05FE0000 and print " * Elf is too large, abort! (size = 0x07EDD894)".

The firmware's entry code (arch/ppc/xbox360/start.S) does not need to be loaded
at its link address: XeLL passes the load address in r4, and the entry code
copies the image from there to the link address before it runs anything else.
So only the addresses in the ELF headers have to change. This tool writes a
copy of the ELF with the entry point, the program headers and the allocated
section headers moved by one constant. The code and data are not touched.

    utils/xbox360-low-load.py obj-ppc/openbios-xbox360.elf openbios-xbox360-lowload.elf

A profile copy of the firmware (a copy that names another mkext) can be
converted the same way, before or after the name is changed.

The default load address 0x02800000 is chosen so that:
  - the image ends below 0x03000000, which the XeLL builds from November 2020
    to October 2026 need (they stage the image below their copy of the file),
    and so below the newer limit 0x05FE0000 as well;
  - it lies far above the start of memory, where the oldest loader keeps its
    page table.

The load copy is only needed until the entry code has copied the image and
sent the five waiting hardware threads on to the run address (the thread
forward in start.S). BootX clears 0x00004000-0x03FFFFFF when it starts, the
load copy included. A firmware without the thread forward would leave its
threads in that memory, so the tool refuses to convert one.
"""
import argparse
import struct
import sys

EHDR = struct.Struct('>16sHHIIIIIHHHHHH')
PHDR = struct.Struct('>IIIIIIII')
SHDR = struct.Struct('>IIIIIIIIII')

PT_LOAD = 1
SHF_ALLOC = 2
EM_PPC = 20
ET_EXEC = 2

DEFAULT_LOAD_ADDRESS = 0x02800000
# Lowest limit of the XeLL loaders read so far (see tests/xbox360-xell-load-test.py).
LOAD_END_LIMIT = 0x03000000
BRANCH_SELF = 0x48000000
PARK_OFFSET = 0x60


class LowLoadError(Exception):
    pass


def read_elf(data):
    """Returns (ehdr fields, list of phdr lists, list of shdr lists) of a 32-bit big-endian ELF."""
    if len(data) < EHDR.size or data[:4] != b'\x7fELF':
        raise LowLoadError('not an ELF file')
    if data[4] != 1 or data[5] != 2:
        raise LowLoadError('not a 32-bit big-endian ELF')
    ehdr = list(EHDR.unpack_from(data, 0))
    (_, e_type, e_machine, _, _, e_phoff, e_shoff, _, _, e_phentsize, e_phnum, e_shentsize, e_shnum, _) = ehdr
    if e_type != ET_EXEC or e_machine != EM_PPC:
        raise LowLoadError('not a PowerPC executable')
    if e_phnum and e_phentsize != PHDR.size:
        raise LowLoadError('unexpected program header size')
    if e_shnum and e_shentsize != SHDR.size:
        raise LowLoadError('unexpected section header size')
    if e_phoff + e_phnum * PHDR.size > len(data) or e_shoff + e_shnum * SHDR.size > len(data):
        raise LowLoadError('headers lie outside the file')
    phdrs = [list(PHDR.unpack_from(data, e_phoff + i * PHDR.size)) for i in range(e_phnum)]
    shdrs = [list(SHDR.unpack_from(data, e_shoff + i * SHDR.size)) for i in range(e_shnum)]
    return ehdr, phdrs, shdrs


def load_segments(phdrs):
    """PT_LOAD program headers that occupy memory."""
    return [p for p in phdrs if p[0] == PT_LOAD and p[5] != 0]


def image_span(phdrs):
    """(lowest physical address, end of the highest segment in memory)."""
    loads = load_segments(phdrs)
    if not loads:
        raise LowLoadError('no loadable segment')
    return min(p[3] for p in loads), max(p[3] + p[5] for p in loads)


def image_word(data, phdrs, offset):
    """The big-endian word at an offset from the start of the image, read from the file."""
    base, _ = image_span(phdrs)
    for p in load_segments(phdrs):
        at = base + offset - p[3]
        if 0 <= at and at + 4 <= p[4]:
            return struct.unpack_from('>I', data, p[1] + at)[0]
    raise LowLoadError('offset 0x%x is not in the file' % offset)


def find_run_base(data, phdrs):
    """The address the firmware runs at, read from its entry code.

    The image starts with "b _entry", and _entry loads the link address of the
    image into r3 ("lis r3, hi" then "addi r3, r3, lo") to copy itself there.
    An ELF without that code would not survive a changed load address, so not
    finding it is an error.
    """
    first = image_word(data, phdrs, 0)
    if (first & 0xFC000003) != 0x48000000:
        raise LowLoadError('the image does not start with a branch to its entry code')
    displacement = first & 0x03FFFFFC
    if displacement & 0x02000000:
        displacement -= 0x04000000
    for i in range(48):
        try:
            lis = image_word(data, phdrs, displacement + i * 4)
            addi = image_word(data, phdrs, displacement + i * 4 + 4)
        except LowLoadError:
            break
        if (lis & 0xFFFF0000) == 0x3C600000 and (addi & 0xFFFF0000) == 0x38630000:
            low = addi & 0xFFFF
            if low & 0x8000:
                low -= 0x10000
            return (((lis & 0xFFFF) << 16) + low) & 0xFFFFFFFF
    raise LowLoadError('no self-relocating entry code found: this is not an Xbox 360 OpenBIOS image')


def has_thread_forward(data, phdrs, run_base):
    """True if the entry code holds the jump it copies behind the load copy's "b ." (slave_forward in start.S)."""
    target = run_base + PARK_OFFSET
    jump = struct.pack('>4I', 0x3C000000 | target >> 16, 0x60000000 | (target & 0xFFFF), 0x7C0903A6, 0x4E800420)
    first = min(load_segments(phdrs), key=lambda p: p[3])
    return jump in data[first[1]:first[1] + min(first[4], 0x4000)]


def low_load(data, load_address=DEFAULT_LOAD_ADDRESS, force=False):
    """Returns (new file contents, description) with all load addresses moved to load_address."""
    ehdr, phdrs, shdrs = read_elf(data)
    base, end = image_span(phdrs)
    size = end - base
    run_base = find_run_base(data, phdrs)
    if ehdr[4] != base:
        raise LowLoadError('entry point 0x%08x is not the start of the image 0x%08x' % (ehdr[4], base))
    if image_word(data, phdrs, PARK_OFFSET) != BRANCH_SELF:
        raise LowLoadError('no "b ." for the waiting threads at image offset 0x%x' % PARK_OFFSET)
    if load_address & 0xFFF:
        raise LowLoadError('the load address must be a multiple of 4096')
    if load_address != run_base and load_address < run_base + size and run_base < load_address + size:
        raise LowLoadError('load address 0x%08x overlaps the firmware\'s run address 0x%08x' %
                           (load_address, run_base))
    if not force:
        if load_address != run_base and not has_thread_forward(data, phdrs, run_base):
            raise LowLoadError('this firmware has no thread forward in its entry code: its five waiting threads '
                               'would stay in the load copy, which BootX clears. Build it from a source with the '
                               'forward (use --force to convert it anyway)')
        if load_address < 0x01000000:
            raise LowLoadError('load address 0x%08x is in the first 16 MiB, where the oldest XeLL loader keeps '
                               'its page table (use --force to allow)' % load_address)
        if load_address != run_base and load_address + size >= LOAD_END_LIMIT:
            raise LowLoadError('the image would end at 0x%08x, not below 0x%08x (use --force to allow)' %
                               (load_address + size, LOAD_END_LIMIT))

    delta = (load_address - base) & 0xFFFFFFFF
    out = bytearray(data)
    ehdr[4] = (ehdr[4] + delta) & 0xFFFFFFFF
    EHDR.pack_into(out, 0, *ehdr)
    for i, p in enumerate(phdrs):
        if p[0] == PT_LOAD and p[5] != 0:
            p[2] = (p[2] + delta) & 0xFFFFFFFF
            p[3] = (p[3] + delta) & 0xFFFFFFFF
            PHDR.pack_into(out, ehdr[5] + i * PHDR.size, *p)
    for i, s in enumerate(shdrs):
        if (s[2] & SHF_ALLOC) and s[5] != 0:
            s[3] = (s[3] + delta) & 0xFFFFFFFF
            SHDR.pack_into(out, ehdr[6] + i * SHDR.size, *s)
    text = ('runs at 0x%08x, loads at 0x%08x-0x%08x (was 0x%08x-0x%08x)' %
            (run_base, load_address, load_address + size, base, end))
    return bytes(out), text


def main():
    parser = argparse.ArgumentParser(description='Move the load address of an Xbox 360 OpenBIOS ELF.')
    parser.add_argument('input')
    parser.add_argument('output')
    parser.add_argument('--load-address', type=lambda v: int(v, 0), default=DEFAULT_LOAD_ADDRESS,
                        help='physical address XeLL loads the image at (default 0x%08x)' % DEFAULT_LOAD_ADDRESS)
    parser.add_argument('--force', action='store_true',
                        help='allow a load address outside the checked range and a firmware without the thread forward')
    args = parser.parse_args()
    try:
        with open(args.input, 'rb') as f:
            data = f.read()
        out, text = low_load(data, args.load_address, args.force)
    except (LowLoadError, OSError) as error:
        print('xbox360-low-load: %s' % error, file=sys.stderr)
        return 1
    with open(args.output, 'wb') as f:
        f.write(out)
    print('%s: %s' % (args.output, text))
    return 0


if __name__ == '__main__':
    sys.exit(main())
