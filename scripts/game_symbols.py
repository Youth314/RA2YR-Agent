#!/usr/bin/env python3
"""Recover vtable-to-class names from the pinned gamemd.exe RTTI data.

The engine build keeps MSVC RTTI for its own classes, so every vtable is
reachable without symbols: the dword before a vtable points at a complete
object locator, which points at a type descriptor whose name is the mangled
class name. This prints one ``vtable_va<TAB>class`` row per table, which is
what turns a raw vtable pointer from a crash dump into a class name.
"""
import argparse
import hashlib
import re
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PINNED_MD5 = "01954ea6f4ebd9617150aad05187ec05"
IMAGE_BASE = 0x400000
TYPE_PREFIX = b".?A"


def sections(data):
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    count = struct.unpack_from("<H", data, pe + 6)[0]
    optional_size = struct.unpack_from("<H", data, pe + 20)[0]
    headers = pe + 24 + optional_size
    out = []
    for i in range(count):
        base = headers + i * 40
        name = data[base:base + 8].rstrip(b"\0").decode("latin1")
        vsize, vaddr, raw_size, raw = struct.unpack_from("<IIII", data, base + 8)
        out.append((name, vaddr, vsize, raw_size, raw))
    return out


class Image:
    def __init__(self, data):
        self.data = data
        self.sections = sections(data)

    def offset(self, address):
        rva = address - IMAGE_BASE
        for _name, vaddr, vsize, raw_size, raw in self.sections:
            if vaddr <= rva < vaddr + max(vsize, raw_size):
                return raw + (rva - vaddr)
        return None

    def address(self, offset):
        for _name, vaddr, _vsize, raw_size, raw in self.sections:
            if raw <= offset < raw + raw_size:
                return IMAGE_BASE + vaddr + (offset - raw)
        return None

    def u32(self, address):
        offset = self.offset(address)
        if offset is None or offset + 4 > len(self.data):
            return None
        return struct.unpack_from("<I", self.data, offset)[0]

    def cstring(self, address):
        offset = self.offset(address)
        if offset is None:
            return None
        end = self.data.find(b"\0", offset)
        if end < 0:
            return None
        return self.data[offset:end].decode("latin1", "replace")


def vtable_names(image):
    """Map every RTTI-visible vtable address to its mangled class name."""
    descriptors = {}
    for match in re.finditer(rb"\.\?AV[\x20-\x7e]{1,80}@@", image.data):
        descriptor = image.address(match.start() - 8)
        if descriptor is not None:
            descriptors[descriptor] = match.group().decode("latin1")
    locators = {}
    rdata = [s for s in image.sections if s[0] == ".rdata"]
    if not rdata:
        raise SystemExit("no .rdata section")
    _, vaddr, _vsize, raw_size, raw = rdata[0]
    blob = image.data[raw:raw + raw_size]
    for offset in range(0, len(blob) - 4, 4):
        pointer = struct.unpack_from("<I", blob, offset)[0]
        if pointer in descriptors:
            locator = IMAGE_BASE + vaddr + offset - 12
            locators[locator] = descriptors[pointer]
    tables = {}
    for offset in range(0, len(blob) - 4, 4):
        pointer = struct.unpack_from("<I", blob, offset)[0]
        if pointer in locators:
            tables[IMAGE_BASE + vaddr + offset + 4] = locators[pointer]
    return tables


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exe", type=Path,
                        default=Path("/mnt/d/Games/RA2/yr20211001/gamemd.exe"),
                        help="pinned gamemd.exe")
    parser.add_argument("--out", type=Path, default=None,
                        help="write TSV here instead of stdout")
    parser.add_argument("--grep", default=None,
                        help="only rows whose class name contains this text")
    args = parser.parse_args(argv)
    if not args.exe.is_file():
        print(f"missing {args.exe}", file=sys.stderr)
        return 1
    data = args.exe.read_bytes()
    digest = hashlib.md5(data).hexdigest()
    if digest != PINNED_MD5:
        print(f"warning: {args.exe} md5 {digest} != pinned {PINNED_MD5}", file=sys.stderr)
    tables = vtable_names(Image(data))
    lines = ["vtable_va\tclass"]
    for address in sorted(tables):
        name = tables[address]
        if args.grep and args.grep not in name:
            continue
        lines.append(f"0x{address:08X}\t{name}")
    text = "\n".join(lines) + "\n"
    if args.out:
        args.out.write_text(text, encoding="utf-8")
        print(f"{len(lines) - 1} vtables -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
