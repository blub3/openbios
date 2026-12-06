#!/usr/bin/env python3
"""Show or set the settings slot of an Xbox 360 OpenBIOS ELF.

    xbox360-settings.py show FILE
    xbox360-settings.py set SOURCE OUTPUT --boot-args="-v" [--sha256 HASH]

(Write --boot-args=VALUE with "=": a value that starts with "-" is otherwise
taken for an option.)

The firmware carries a slot (arch/ppc/xbox360/settings.c): the 16-byte tag
"OSX360-SETTINGS" and its zero, then 240 bytes of text, zero as built. "set"
copies SOURCE to OUTPUT with the text "boot-args=VALUE" in the slot; nothing
else in the file changes. The rules are those the firmware checks again at
start (xbox360_settings_parse): a value of 1 to 127 characters from
A-Z a-z 0-9 and " -_=.,:/", no space at either end, no two spaces together.
SOURCE must have an empty slot, and OUTPUT must not exist.

It works on the file as built, its low-load copy and its profile copies alike
(the slot is in the file's data; the other tools change only headers and the
archive name). Documentation/xbox360/boot-settings.md.
"""
import argparse
import hashlib
import sys
from pathlib import Path

TAG = b"OSX360-SETTINGS\0"
TEXT_SIZE = 240
SLOT_SIZE = len(TAG) + TEXT_SIZE
ARGS_MAX = 127
NAMES = ("boot-args",)

# Results, the same numbers as XBOX360_SETTINGS_* in arch/ppc/xbox360/settings.h.
EMPTY, SET, BAD_TAG, NO_END, TAIL, BYTE, LINE, NAME, TWICE, VALUE = 0, 1, -1, -2, -3, -4, -5, -6, -7, -8
REASONS = {
    EMPTY: "empty", SET: "accepted", BAD_TAG: "no tag", NO_END: "text without end",
    TAIL: "bytes after the end", BYTE: "a byte not allowed", LINE: "a line without name=value",
    NAME: "a name not known", TWICE: "a name given twice", VALUE: "a value not allowed",
}

NAME_CHARS = set(b"abcdefghijklmnopqrstuvwxyz0123456789-")
ARGS_CHARS = set(b"abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 -_=.,:/")


def parse_slot(slot: bytes):
    """Return (result, boot_args) exactly as xbox360_settings_parse does."""
    if len(slot) != SLOT_SIZE or slot[:len(TAG)] != TAG:
        return BAD_TAG, ""
    text = slot[len(TAG):]
    end = text.find(b"\0")
    if end < 0:
        return NO_END, ""
    if any(text[end:]):
        return TAIL, ""
    if end == 0:
        return EMPTY, ""
    text = text[:end]
    if any(c != 0x0A and not 0x20 <= c <= 0x7E for c in text):
        return BYTE, ""
    lines = text.split(b"\n")
    if lines[-1] == b"":
        lines.pop()             # one newline may end the text
    args = None
    for line in lines:
        eq = 0
        while eq < len(line) and line[eq] in NAME_CHARS:
            eq += 1
        if eq == 0 or eq == len(line) or line[eq] != ord("=") or eq > 31:
            return LINE, ""
        if line[:eq].decode() not in NAMES:
            return NAME, ""
        if args is not None:
            return TWICE, ""
        value = line[eq + 1:]
        if not 1 <= len(value) <= ARGS_MAX or value[:1] == b" " or value[-1:] == b" ":
            return VALUE, ""
        if any(c not in ARGS_CHARS for c in value) or b"  " in value:
            return VALUE, ""
        args = value.decode()
    return SET, args


def find_slot(image: bytes) -> int:
    if image[:7] != b"\x7fELF\x01\x02\x01" or image[16:20] != b"\x00\x02\x00\x14":
        raise ValueError("expected a 32-bit big-endian PowerPC executable")
    first = image.find(TAG)
    if first < 0:
        raise ValueError("no settings slot in this file (a firmware from before the slot?)")
    if image.find(TAG, first + 1) >= 0:
        raise ValueError("the settings tag appears more than once")
    if first + SLOT_SIZE > len(image):
        raise ValueError("the settings slot runs past the end of the file")
    return first


def set_boot_args(image: bytes, value: str) -> bytes:
    at = find_slot(image)
    result, _ = parse_slot(image[at:at + SLOT_SIZE])
    if result != EMPTY:
        raise ValueError("the source's slot is not empty (%s): start from a file as built"
                         % REASONS.get(result, result))
    text = ("boot-args=" + value).encode("ascii", "strict") if value.isascii() else None
    if text is None or len(text) >= TEXT_SIZE:
        raise ValueError("boot-args not allowed: not ASCII or too long")
    slot = TAG + text.ljust(TEXT_SIZE, b"\0")
    result, parsed = parse_slot(slot)
    if result != SET or parsed != value:
        raise ValueError("boot-args not allowed (%s)" % REASONS.get(result, result))
    updated = image[:at] + slot + image[at + SLOT_SIZE:]
    assert len(updated) == len(image)
    return updated


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    show = sub.add_parser("show", help="print the slot's text and what the firmware would do with it")
    show.add_argument("file", type=Path)
    put = sub.add_parser("set", help="write a copy with boot-args in the slot")
    put.add_argument("source", type=Path)
    put.add_argument("output", type=Path)
    put.add_argument("--boot-args", required=True)
    put.add_argument("--sha256", help="expected SHA-256 of the new file")
    args = parser.parse_args()
    try:
        if args.command == "show":
            image = args.file.read_bytes()
            at = find_slot(image)
            slot = image[at:at + SLOT_SIZE]
            result, value = parse_slot(slot)
            text = slot[len(TAG):].split(b"\0", 1)[0]
            print("slot at file offset 0x%x" % at)
            print("text: %r" % text.decode("latin-1"))
            print("firmware: %s%s" % (REASONS.get(result, result),
                                      (", boot-args \"%s\"" % value) if result == SET else ""))
            return 0
        image = args.source.read_bytes()
        updated = set_boot_args(image, args.boot_args)
        digest = hashlib.sha256(updated).hexdigest()
        if args.sha256 is not None and args.sha256.lower() != digest:
            raise ValueError("SHA-256 mismatch: got %s" % digest)
        with args.output.open("xb") as output:
            output.write(updated)
        print("%s  %s" % (digest, args.output))
        print("md5 %s" % hashlib.md5(updated).hexdigest())
        return 0
    except (OSError, ValueError) as error:
        print("xbox360-settings: %s" % error, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
