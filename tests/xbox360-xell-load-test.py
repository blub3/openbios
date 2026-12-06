#!/usr/bin/env python3
"""Load an Xbox 360 OpenBIOS ELF the way XeLL does, then run its entry code.

    python3 tests/xbox360-xell-load-test.py [obj-ppc/openbios-xbox360.elf]

Three generations of XeLL's ELF loader (libxenon drivers/elf/elf.c) are modelled
from their source:

  sections     before commit 7bf0482 (read at f7bbc68): copies every allocated
               section to its sh_addr. In use from 2011 to November 2020.
  staged-2020  7bf0482 up to cddbd6d: builds the image in a buffer at
               0x08000000 + p_paddr, with its copy of the file at 0x0B000000,
               then copies the buffer to address 0. Refuses a file of
               0x03000000 bytes or more.
  staged-2026  cddbd6d (October 2026) on: the same, with the file at 0x0DFE0000,
               and refuses an image that ends at or above 0x05FE0000.

All three jump to e_entry with the entry address in r4, send hardware threads
1 to 5 to e_entry + 0x60, and write their argument block at e_entry + 8.

The firmware as built (loaded at its run address) must load with "sections"
and is refused by "staged-2026": that is the fault this test was written for.
The low-load copy made by utils/xbox360-low-load.py must load with all three.

After each load, the firmware's own entry code is run by a small PowerPC
interpreter, with all six threads and an instruction cache per thread that only
icbi empties, until the main thread has zeroed .bss. Then the test checks that
the firmware and the five waiting threads are where the platform driver
expects them (XenonSMP.cpp in osx360-drivers): the image at its run address,
"b ." at run address + 0x60 with the threads in it, and nothing after it.

What this cannot show: that a real XeLL build behaves like these models, and
anything the firmware does after the entry code.

Without a firmware ELF (none given, none built) only the checks of the
low-load tool run, on a small made-up image.
"""
import argparse
import importlib.util
import struct
import sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('lowload', root / 'utils/xbox360-low-load.py')
lowload = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lowload)

M32 = 0xFFFFFFFF
M64 = 0xFFFFFFFFFFFFFFFF
RAM_SIZE = 0x20000000
SHT_NOBITS = 8
PT_LOAD, PT_DYNAMIC, PT_NOTE = 1, 2, 4
ARGV_MAGIC = 0x5F617267                 # "_arg"
PARKED_MSR = 0x9000000002003000         # measured on threads XeLL parked (osx360-drivers platform log)
BRANCH_SELF = 0x48000000
NOP = 0x60000000
PARK = 0x60
SPRG0 = 272


class Refused(Exception):
    """The loader prints a message and returns to its menu."""


class Broken(Exception):
    """The loader would overwrite itself or the image, or its behaviour is not known."""


class EmulationError(Exception):
    pass


class Stop(Exception):
    pass


# ---------------------------------------------------------------------------------------------
# Memory: 512 MiB, kept as 4 KiB pages. A page nobody wrote reads as 0xA5 bytes, which is not a
# PowerPC instruction the interpreter knows, so running into such memory fails the test.
# ---------------------------------------------------------------------------------------------

class Memory:
    PAGE = 0x1000

    def __init__(self):
        self.pages = {}
        self.guard = (0, 0)             # writes in this range are an error (the loader's own code)
        self.log_range = (0, 0)
        self.log = []                   # (clock, address) of writes in log_range
        self.clock = 0

    def _check(self, addr, size):
        if addr < 0 or addr + size > RAM_SIZE:
            raise EmulationError('access outside RAM at 0x%x' % addr)

    def read(self, addr, size):
        self._check(addr, size)
        out = bytearray()
        while size:
            offset = addr & (self.PAGE - 1)
            count = min(size, self.PAGE - offset)
            page = self.pages.get(addr >> 12)
            out += page[offset:offset + count] if page is not None else b'\xA5' * count
            addr += count
            size -= count
        return bytes(out)

    def write(self, addr, data):
        self._check(addr, len(data))
        if addr < self.guard[1] and self.guard[0] < addr + len(data):
            raise EmulationError('write at 0x%08x into the loader\'s code while threads may still run it' % addr)
        if addr < self.log_range[1] and self.log_range[0] < addr + len(data):
            self.log.append((self.clock, addr))
        position = 0
        while position < len(data):
            offset = addr & (self.PAGE - 1)
            count = min(len(data) - position, self.PAGE - offset)
            page = self.pages.get(addr >> 12)
            if page is None:
                page = self.pages[addr >> 12] = bytearray(b'\xA5' * self.PAGE)
            page[offset:offset + count] = data[position:position + count]
            addr += count
            position += count

    def fill(self, addr, size, value):
        self.write(addr, bytes([value]) * size)

    def move(self, dst, src, size):
        """Copy between ranges that do not overlap. Pages nobody wrote stay unwritten."""
        while size:
            count = min(size, self.PAGE - (dst & (self.PAGE - 1)), self.PAGE - (src & (self.PAGE - 1)))
            if (src >> 12) in self.pages:
                self.write(dst, self.read(src, count))
            elif count == self.PAGE:
                self.pages.pop(dst >> 12, None)
            else:
                self.fill(dst, count, 0xA5)
            dst += count
            src += count
            size -= count

    def word(self, addr):
        page = self.pages.get(addr >> 12)
        offset = addr & 0xFFC
        if page is None or addr & 3:
            return struct.unpack('>I', self.read(addr, 4))[0]
        return int.from_bytes(page[offset:offset + 4], 'big')

    def set_word(self, addr, value):
        self.write(addr, value.to_bytes(4, 'big'))


# ---------------------------------------------------------------------------------------------
# XeLL loader models. Each returns (entry address, range of the loader's own code).
# ---------------------------------------------------------------------------------------------

def write_argv(mem, entry):
    """struct __argv of libxenon: magic, command line, length, argc, argv, endARGV."""
    if entry != 0:
        mem.write(entry + 8, struct.pack('>6I', ARGV_MAGIC, 0x8A000100, 16, 1, 0x8A000000, 0x8A000008))


def load_by_sections(mem, data):
    ehdr, _, shdrs = lowload.read_elf(data)
    code = (0x07FF0000, 0x08000000)
    in_use = [(0x07F80000, 0x07FE0000, 'staging buffer'), (0x07FE0000, 0x07FF0000, 'device tree'),
              (code[0], code[1], 'code'), (0x08000000, 0x08000000 + len(data), 'copy of the file')]
    mem.write(0x08000000, data)
    for s in shdrs:
        flags, addr, offset, size = s[2], s[3] & 0x7FFFFFFF, s[4], s[5]
        if not (flags & lowload.SHF_ALLOC) or size == 0:
            continue
        # The loader's page table lies at the start of its own image at address 0 and a section
        # on it is redirected or stops the loader ("!PT"). Its size is not known here, so
        # anything in the first 16 MiB counts as not known.
        if addr < 0x01000000:
            raise Broken('section at 0x%08x may lie on the loader\'s page table' % addr)
        if addr + size > RAM_SIZE:
            raise Broken('section at 0x%08x ends outside RAM' % addr)
        for start, end, what in in_use:
            if addr < end and start < addr + size:
                raise Broken('section at 0x%08x overwrites the loader\'s %s' % (addr, what))
        if s[1] == SHT_NOBITS:
            mem.fill(addr, size, 0)
        else:
            mem.write(addr, data[offset:offset + size])
    write_argv(mem, ehdr[4])
    return ehdr[4], code


def load_staged(mem, data, limit, limit_is_mapped_size, file_at):
    ehdr, phdrs, _ = lowload.read_elf(data)
    staging = 0x08000000
    code = (0x07F80000, 0x08000000)
    parts = [p for p in phdrs if p[0] in (PT_LOAD, PT_DYNAMIC, PT_NOTE) and p[5] != 0]
    mapped = max([p[3] + p[5] for p in parts] or [0])
    checked = mapped if limit_is_mapped_size else len(data)
    if checked >= limit:
        raise Refused(' * Elf is too large, abort! (size = 0x%.8X)' % checked)
    mem.write(file_at, data)
    for p in parts:
        offset, paddr, filesz, memsz = p[1], p[3], p[4], p[5]
        if staging + paddr + memsz > file_at:
            raise Broken('the image at 0x%08x is staged over the loader\'s copy of the file' % paddr)
        mem.fill(staging + paddr, memsz, 0)
        mem.write(staging + paddr, data[offset:offset + filesz])
    mem.move(0, staging, mapped)
    write_argv(mem, ehdr[4])
    return ehdr[4], code


LOADERS = [
    ('sections', load_by_sections),
    ('staged-2020', lambda mem, data: load_staged(mem, data, 0x03000000, False, 0x0B000000)),
    ('staged-2026', lambda mem, data: load_staged(mem, data, 0x05FE0000, True, 0x0DFE0000)),
]


# ---------------------------------------------------------------------------------------------
# PowerPC interpreter for the instructions the entry code uses.
# ---------------------------------------------------------------------------------------------

def sext(value, bits):
    return value - (1 << bits) if value & (1 << (bits - 1)) else value


class Thread:
    def __init__(self, pir, pc, r3, r4):
        self.pir = pir
        self.r = [0] * 32
        self.r[3], self.r[4] = r3, r4
        self.pc = pc
        self.lr = self.ctr = self.cr = 0
        self.msr = PARKED_MSR
        self.lines = {}                 # instruction cache: line address -> 128 bytes
        self.spinning = False           # in "b .": nothing changes until the line is invalidated
        self.visited = set()


def set_cr(t, field, a, b):
    bits = 8 if a < b else 4 if a > b else 2
    shift = 28 - 4 * field
    t.cr = (t.cr & ~(0xF << shift)) | (bits << shift)


def address(t, value):
    value &= M64 if t.msr >> 63 else M32
    if value >= RAM_SIZE:
        raise EmulationError('thread %d at 0x%x uses address 0x%x outside RAM' % (t.pir, t.pc, value))
    return value


def condition(t, bo, bi):
    ok = True
    if not bo & 4:
        t.ctr = (t.ctr - 1) & M64
        ok = ((t.ctr & (M64 if t.msr >> 63 else M32)) != 0) != bool(bo & 2)
    if ok and not bo & 16:
        ok = ((t.cr >> (31 - bi)) & 1) == ((bo >> 3) & 1)
    return ok


def compile_word(w):
    """Returns a function (machine, thread) that executes instruction word w."""
    op = w >> 26
    rd, ra, rb = (w >> 21) & 31, (w >> 16) & 31, (w >> 11) & 31
    imm = w & 0xFFFF
    simm = sext(imm, 16)
    xo = (w >> 1) & 0x3FF

    if op in (14, 15):                                  # addi, addis
        value = simm << 16 if op == 15 else simm
        def f(m, t):
            t.r[rd] = ((t.r[ra] if ra else 0) + value) & M64
            t.pc += 4
    elif op in (24, 25):                                # ori, oris
        value = imm << 16 if op == 25 else imm
        def f(m, t):
            t.r[ra] = t.r[rd] | value
            t.pc += 4
    elif op == 18:                                      # b, bl, ba
        target, absolute, link = sext(w & 0x03FFFFFC, 26), w & 2, w & 1
        def f(m, t):
            if link:
                t.lr = t.pc + 4
            new = target if absolute else t.pc + target
            t.spinning = new == t.pc
            t.pc = new & M64
    elif op == 16:                                      # bc
        target, absolute, link = sext(w & 0xFFFC, 16), w & 2, w & 1
        def f(m, t):
            if link:
                t.lr = t.pc + 4
            if condition(t, rd, ra):
                t.pc = (target if absolute else t.pc + target) & M64
            else:
                t.pc += 4
    elif op == 19 and xo in (16, 528):                  # bclr, bcctr
        def f(m, t):
            new = (t.lr if xo == 16 else t.ctr) & ~3
            if w & 1:
                t.lr = t.pc + 4
            t.pc = new if condition(t, rd | (4 if xo == 528 else 0), ra) else t.pc + 4
    elif op == 19 and xo == 150:                        # isync
        def f(m, t):
            t.pc += 4
    elif op in (10, 11):                                # cmpli, cmpi
        def f(m, t):
            a = t.r[ra] if rd & 1 else t.r[ra] & M32
            if op == 11:
                set_cr(t, rd >> 2, sext(a, 64 if rd & 1 else 32), simm)
            else:
                set_cr(t, rd >> 2, a, imm)
            t.pc += 4
    elif op == 21:                                      # rlwinm
        mb, me = (w >> 6) & 31, (w >> 1) & 31
        mask = 0
        i = mb
        while True:
            mask |= 0x80000000 >> i
            if i == me:
                break
            i = (i + 1) & 31
        def f(m, t):
            x = t.r[rd] & M32
            t.r[ra] = (((x << rb) | (x >> (32 - rb))) & M32) & mask if rb else x & mask
            if w & 1:
                set_cr(t, 0, sext(t.r[ra], 32), 0)
            t.pc += 4
    elif op == 30 and ((w >> 2) & 7) in (0, 1):         # rldicl, rldicr
        sh = rb | ((w >> 1) & 1) << 5
        mbe = ((w >> 6) & 31) | ((w >> 5) & 1) << 5
        mask = (M64 >> mbe) if ((w >> 2) & 7) == 0 else (M64 << (63 - mbe)) & M64
        def f(m, t):
            x = t.r[rd]
            t.r[ra] = (((x << sh) | (x >> (64 - sh))) & M64 if sh else x) & mask
            t.pc += 4
    elif op == 32:                                      # lwz
        def f(m, t):
            t.r[rd] = m.mem.word(address(t, (t.r[ra] if ra else 0) + simm))
            t.pc += 4
    elif op == 36:                                      # stw
        def f(m, t):
            m.mem.set_word(address(t, (t.r[ra] if ra else 0) + simm), t.r[rd] & M32)
            t.pc += 4
    elif op == 31 and xo in (0, 32):                    # cmp, cmpl
        def f(m, t):
            a, b = t.r[ra], t.r[rb]
            if not rd & 1:
                a, b = a & M32, b & M32
            if xo == 0:
                bits = 64 if rd & 1 else 32
                a, b = sext(a, bits), sext(b, bits)
            set_cr(t, rd >> 2, a, b)
            t.pc += 4
    elif op == 31 and xo in (40, 266, 444, 28):         # subf, add, or, and
        def f(m, t):
            if xo == 40:
                t.r[rd] = (t.r[rb] - t.r[ra]) & M64
            elif xo == 266:
                t.r[rd] = (t.r[ra] + t.r[rb]) & M64
            elif xo == 444:
                t.r[ra] = t.r[rd] | t.r[rb]
            else:
                t.r[ra] = t.r[rd] & t.r[rb]
            if w & 1:
                raise EmulationError('record form not modelled at 0x%x' % t.pc)
            t.pc += 4
    elif op == 31 and xo == 83:                         # mfmsr
        def f(m, t):
            t.r[rd] = t.msr
            t.pc += 4
    elif op == 31 and xo in (146, 178):                 # mtmsr, mtmsrd
        def f(m, t):
            t.msr = t.r[rd] if xo == 178 else (t.msr & ~M32) | (t.r[rd] & M32)
            t.pc += 4
    elif op == 31 and xo in (339, 467):                 # mfspr, mtspr
        spr = ra | rb << 5
        def f(m, t):
            if xo == 467:
                if spr == SPRG0:
                    raise Stop()
                if spr == 8:
                    t.lr = t.r[rd]
                elif spr == 9:
                    t.ctr = t.r[rd]
                else:
                    raise EmulationError('mtspr %d not modelled at 0x%x' % (spr, t.pc))
            elif spr == 8:
                t.r[rd] = t.lr
            elif spr == 9:
                t.r[rd] = t.ctr
            elif spr == 1023:
                t.r[rd] = t.pir
            else:
                raise EmulationError('mfspr %d not modelled at 0x%x' % (spr, t.pc))
            t.pc += 4
    elif op == 31 and xo in (54, 86, 598):              # dcbst, dcbf, sync
        def f(m, t):
            t.pc += 4
    elif op == 31 and xo == 982:                        # icbi
        def f(m, t):
            m.invalidate(address(t, (t.r[ra] if ra else 0) + t.r[rb]))
            t.pc += 4
    else:
        def f(m, t):
            raise EmulationError('thread %d: instruction 0x%08x at 0x%08x is not modelled' % (t.pir, w, t.pc))
    return f


class Machine:
    LINE = 128                                          # cache line of the Xenon processor

    def __init__(self, mem, code_ranges):
        self.mem = mem
        self.code_ranges = code_ranges
        self.threads = []
        self.compiled = {}

    def invalidate(self, addr):
        line = addr & ~(self.LINE - 1)
        for t in self.threads:
            if t.lines.pop(line, None) is not None and (t.pc & ~(self.LINE - 1)) == line:
                t.spinning = False

    def step(self, t):
        pc = t.pc
        for start, end in self.code_ranges:
            if start <= pc < end:
                break
        else:
            raise EmulationError('thread %d runs at 0x%08x, outside the image' % (t.pir, pc))
        line = pc & ~(self.LINE - 1)
        cached = t.lines.get(line)
        if cached is None:
            cached = t.lines[line] = self.mem.read(line, self.LINE)
        w = int.from_bytes(cached[pc - line:pc - line + 4], 'big')
        f = self.compiled.get(w)
        if f is None:
            f = self.compiled[w] = compile_word(w)
        if t.pir:
            t.visited.add(pc)
        f(self, t)

    def run(self, master, others, arrivals, limit=8000000):
        """arrivals[i]: main thread step at which others[i] reaches the image; None: after the main thread is done."""
        self.threads = [master]
        waiting = sorted(((a, i) for i, a in enumerate(arrivals) if a is not None))
        late = [others[i] for i, a in enumerate(arrivals) if a is None]
        active = []
        steps = 0
        while True:
            while waiting and waiting[0][0] <= steps:
                active.append(others[waiting.pop(0)[1]])
                self.threads.append(active[-1])
            self.mem.clock = steps
            try:
                self.step(master)
            except Stop:
                break
            steps += 1
            for t in active:
                if not t.spinning:
                    self.step(t)
            if steps > limit:
                raise EmulationError('the main thread did not reach the end of the entry code')
        active += [others[i] for _, i in waiting] + late
        self.threads = [master] + active
        for _ in range(1000):
            running = [t for t in active if not t.spinning]
            if not running:
                break
            for t in running:
                self.step(t)
        else:
            raise EmulationError('a waiting thread did not come to rest')
        return steps


# ---------------------------------------------------------------------------------------------
# One start: load with a loader model, run the entry code, check the result.
# ---------------------------------------------------------------------------------------------

def start(data, loader, arrivals, forward_expected=True):
    """Returns a dictionary of facts about the start, or raises on any failed check."""
    mem = Memory()
    entry, loader_code = loader(mem, data)
    ehdr, phdrs, shdrs = lowload.read_elf(data)
    load_base, load_end = lowload.image_span(phdrs)
    run_base = lowload.find_run_base(data, phdrs)
    size = load_end - load_base
    file_size = max(p[3] + p[4] for p in lowload.load_segments(phdrs)) - load_base
    assert entry == load_base, 'entry point is not the start of the image'

    loaded = mem.read(load_base, file_size)             # the image as the loader left it
    assert loaded[8:12] == struct.pack('>I', ARGV_MAGIC)
    mem.guard = loader_code
    mem.log_range = (load_base, load_base + Machine.LINE)
    machine = Machine(mem, [(load_base, load_base + file_size), (run_base, run_base + size)])
    master = Thread(0, entry, 0x05FE0000, entry)
    others = [Thread(pir, entry + PARK, pir, entry) for pir in range(1, 6)]
    steps = machine.run(master, others, arrivals)

    def check(condition, text):
        if not condition:
            raise AssertionError(text)

    check(run_base <= master.pc < run_base + size, 'the main thread ends at 0x%08x, not in the run copy' % master.pc)
    check(not master.msr >> 63, 'the main thread is still in 64-bit mode')
    vectors = sext(struct.unpack('>I', loaded[:4])[0] & 0x03FFFFFC, 26)     # "b _entry": the vectors end there
    check(mem.read(0, vectors) == loaded[:vectors], 'the exception vectors at address 0 differ from the image')
    check(mem.read(run_base, file_size) == loaded, 'the run copy differs from the loaded image')
    for s in shdrs:
        if s[1] == SHT_NOBITS and (s[2] & lowload.SHF_ALLOC) and s[5]:
            at = s[3] - load_base + run_base
            check(not any(mem.read(at, s[5])), '.bss at 0x%08x is not zero' % at)

    # What XenonSMP.cpp checks before it touches the parking loop.
    check((mem.word(run_base) & 0xFC000003) == 0x48000000, 'no branch at the run address')
    check(mem.word(run_base + 8) == ARGV_MAGIC, 'no XeLL argument block at run address + 8')
    check(mem.word(run_base + PARK) == BRANCH_SELF, 'no "b ." at run address + 0x60')
    check(not any(mem.read(run_base + PARK + 4, 0x100 - PARK - 4)), 'run address + 0x64..0xFF is not empty')

    forwarded = load_base != run_base and mem.word(load_base + PARK) == NOP
    resting = load_base + PARK if (load_base != run_base and not forwarded) else run_base + PARK
    allowed = {run_base + PARK} | {load_base + PARK + 4 * i for i in range(5)}
    for t in others:
        check(t.spinning and t.pc == resting,
              'thread %d rests at 0x%08x, expected 0x%08x' % (t.pir, t.pc, resting))
        check(t.r[3] == t.pir and t.msr == PARKED_MSR, 'thread %d lost its state' % t.pir)
        check(t.visited <= allowed, 'thread %d ran code at %s' %
              (t.pir, ', '.join('0x%08x' % a for a in sorted(t.visited - allowed))))
    if load_base != run_base and forward_expected:
        check(forwarded, 'the five waiting threads stay in the load copy at 0x%08x: this firmware does not '
                         'move them to its run address' % (load_base + PARK))
    writes = [(clock, addr) for clock, addr in mem.log if load_base != run_base]
    return {'steps': steps, 'load': load_base, 'run': run_base, 'end': load_end, 'forwarded': forwarded,
            'threads_at': resting, 'writes': writes}


def tool_checks():
    """The low-load tool on a made-up image: headers move, nothing else does."""
    run, size = 0x07E00000, 0x400
    image = bytearray(size)
    struct.pack_into('>I', image, 0, 0x48000100)            # b +0x100
    struct.pack_into('>I', image, PARK, BRANCH_SELF)
    struct.pack_into('>2I', image, 0x100, 0x3C6007E0, 0x38630000)   # lis r3, 0x07E0; addi r3, r3, 0
    struct.pack_into('>4I', image, 0x140, 0x3C0007E0, 0x60000060, 0x7C0903A6, 0x4E800420)   # slave_forward
    names = b'\0.text\0.bss\0.shstrtab\0'
    offset = 0x100
    sections = [(0, 0, 0, 0, 0, 0), (1, 1, 6, run, offset, size), (7, SHT_NOBITS, 3, run + size, offset + size, 0x200),
                (12, 3, 0, 0, offset + size, len(names))]
    shoff = offset + size + len(names)
    data = bytearray(shoff + 40 * len(sections))
    lowload.EHDR.pack_into(data, 0, b'\x7fELF\x01\x02\x01' + bytes(9), 2, 20, 1, run, 52, shoff, 0, 52, 32, 2, 40,
                           len(sections), 3)
    lowload.PHDR.pack_into(data, 52, PT_LOAD, offset, run, run, size, size + 0x200, 7, 0x100)
    lowload.PHDR.pack_into(data, 84, 0x6474E551, 0, 0, 0, 0, 0, 6, 16)
    data[offset:offset + size] = image
    data[offset + size:offset + size + len(names)] = names
    for i, (name, kind, flags, addr, at, length) in enumerate(sections):
        lowload.SHDR.pack_into(data, shoff + 40 * i, name, kind, flags, addr, at, length, 0, 0, 4, 0)
    data = bytes(data)

    low, _ = lowload.low_load(data)
    ehdr, phdrs, shdrs = lowload.read_elf(low)
    assert ehdr[4] == lowload.DEFAULT_LOAD_ADDRESS
    assert phdrs[0][2] == phdrs[0][3] == lowload.DEFAULT_LOAD_ADDRESS and phdrs[1][2] == phdrs[1][3] == 0
    assert [s[3] for s in shdrs] == [0, lowload.DEFAULT_LOAD_ADDRESS, lowload.DEFAULT_LOAD_ADDRESS + size, 0]
    assert low[offset:shoff] == data[offset:shoff], 'the tool changed more than headers'
    assert lowload.find_run_base(low, phdrs) == run
    assert lowload.low_load(low, run)[0] == data, 'moving back does not give the original file'
    for bad_address, force in ((0x00800000, False), (0x02F00800, False), (0x05800000, False), (run - 0x200, True)):
        try:
            lowload.low_load(data, bad_address, force)
        except lowload.LowLoadError:
            continue
        raise AssertionError('the tool accepted load address 0x%08x' % bad_address)
    broken = bytearray(data)
    struct.pack_into('>I', broken, offset + 0x100, 0x60000000)
    try:
        lowload.low_load(bytes(broken))
    except lowload.LowLoadError:
        pass
    else:
        raise AssertionError('the tool accepted an image without self-relocating entry code')
    old = bytearray(data)
    struct.pack_into('>I', old, offset + 0x148, 0x60000000)
    try:
        lowload.low_load(bytes(old))
    except lowload.LowLoadError:
        assert lowload.low_load(bytes(old), force=True)[0][offset:shoff] == bytes(old[offset:shoff])
    else:
        raise AssertionError('the tool accepted a firmware without the thread forward')
    print('low-load tool: headers moved, contents unchanged, round trip identical, bad input refused')


def main():
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('firmware', nargs='?', help='firmware ELF as built (default: obj-ppc/openbios-xbox360.elf)')
    parser.add_argument('--old-firmware', action='store_true',
                        help='look at a firmware from before the thread forward in start.S: its waiting threads '
                             'stay in the load copy, which BootX clears, so its low-load copy is not for a console')
    args = parser.parse_args()
    tool_checks()

    path = Path(args.firmware) if args.firmware else root / 'obj-ppc/openbios-xbox360.elf'
    if not path.exists():
        if args.firmware:
            sys.exit('%s not found' % path)
        print('no firmware ELF built: the loader and entry code checks did not run')
        return
    plain = path.read_bytes()
    _, phdrs, _ = lowload.read_elf(plain)
    base, end = lowload.image_span(phdrs)
    if base != lowload.find_run_base(plain, phdrs):
        sys.exit('%s is already a low-load copy: give the ELF as built' % path)
    low, text = lowload.low_load(plain, force=args.old_firmware)
    print('%s: image 0x%08x-0x%08x; low-load copy %s' % (path.name, base, end, text))
    everyone_early = [0] * 5

    # The firmware as built.
    result = start(plain, LOADERS[0][1], everyone_early)
    assert result['threads_at'] == base + PARK and not result['writes']
    print('as built, sections: loads; %d steps; threads wait at 0x%08x' % (result['steps'], result['threads_at']))
    for name, loader in LOADERS[1:]:
        try:
            start(plain, loader, everyone_early)
        except Refused as message:
            print('as built, %s: refused with "%s"' % (name, str(message).strip()))
            assert name == 'staged-2026' and ('0x%.8X' % end) in str(message)
        except Broken as reason:
            print('as built, %s: cannot load (%s)' % (name, reason))
            assert name == 'staged-2020'
        else:
            raise AssertionError('as built, %s: loads, but the image ends at 0x%08x' % (name, end))

    # The low-load copy with every loader.
    forward = not args.old_firmware
    for name, loader in LOADERS:
        result = start(low, loader, everyone_early, forward)
        print('low-load, %s: loads; %d steps; firmware at 0x%08x; threads wait at 0x%08x' %
              (name, result['steps'], result['run'], result['threads_at']))
    if not result['forwarded']:
        print('PASS for the main thread only. This firmware has no thread forward: the waiting threads stay at '
              '0x%08x, in memory BootX clears. Do not use its low-load copy on a console.' % result['threads_at'])
        return

    # Threads that arrive at other times: before the forward is written, between its two writes,
    # just after, and after the main thread has left the entry code.
    low_base = result['load']
    stub = min(clock for clock, addr in result['writes'] if addr > low_base + PARK)
    patch = max(clock for clock, addr in result['writes'] if addr == low_base + PARK)
    assert stub < patch, 'the "b ." is replaced before the code behind it is complete'
    cases = [[0, result['steps'] // 2, stub - 3, stub + 1, patch], [patch + 1, patch + 2, patch + 9, None, None],
             [None] * 5, [stub, stub + 2, patch - 1, patch, patch + 1]]
    for name, loader in LOADERS:
        for arrivals in cases:
            other = start(low, loader, arrivals)
            assert other['threads_at'] == result['run'] + PARK
    print('low-load: the same result with %d other arrival orders of the waiting threads, on each loader' % len(cases))
    print('PASS')


if __name__ == '__main__':
    main()
