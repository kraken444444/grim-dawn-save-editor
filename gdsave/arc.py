""".arc archive reader — used here mainly for Text_EN.arc localization.

Layout (little-endian):
    header:  u32 magic 'ARC'(0x435241), u32 version(3),
             u32 file_entries, u32 data_records,
             u32 record_table_size, u32 string_table_size, u32 record_table_offset
    at record_table_offset: data_records x part {u32 offset, u32 csize, u32 dsize}
    then string table (filenames, raw ascii indexed by offset)
    then file_entries x record {u32 entry_type, u32 offset, u32 csize, u32 dsize,
             u32 adler32, u64 filetime, u32 parts, u32 first_part,
             u32 name_len, u32 name_offset}
    file bytes: concatenated parts, each LZ4 block-compressed unless csize==dsize
"""

from __future__ import annotations

import struct
from pathlib import Path

import lz4.block

from .codec import GDFormatError

ARC_MAGIC = 0x435241


class ArcFile:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        (magic, version, file_entries, data_records,
         rt_size, st_size, rt_offset) = struct.unpack_from("<IIIIIII", self.data, 0)
        if magic != ARC_MAGIC or version != 3:
            raise GDFormatError(f"{self.path.name}: not an ARC v3 archive")
        self.rt_offset = rt_offset
        self.rt_size = rt_size
        self.st_size = st_size

        pos = rt_offset + rt_size + st_size
        self.entries: dict[str, tuple] = {}
        for _ in range(file_entries):
            (entry_type, offset, csize, dsize, _adler, _ftime, parts,
             first_part, name_len, name_offset) = struct.unpack_from("<IIIIIQIIII", self.data, pos)
            pos += 44
            name_pos = rt_offset + rt_size + name_offset
            name = self.data[name_pos:name_pos + name_len].decode("latin-1")
            if name:
                self.entries[name] = (entry_type, offset, csize, dsize, parts, first_part)

    def names(self):
        return self.entries.keys()

    def read_file(self, name: str) -> bytes | None:
        e = self.entries.get(name)
        if e is None:
            return None
        entry_type, offset, csize, dsize, parts, first_part = e
        if entry_type == 1 and csize == dsize:
            return self.data[offset:offset + csize]
        out = bytearray()
        for i in range(parts):
            ppos = self.rt_offset + (first_part + i) * 12
            p_off, p_csize, p_dsize = struct.unpack_from("<III", self.data, ppos)
            chunk = self.data[p_off:p_off + p_csize]
            if p_csize != p_dsize:
                chunk = lz4.block.decompress(chunk, uncompressed_size=p_dsize)
            out += chunk
        return bytes(out)


def load_localization(path: str | Path) -> dict[str, str]:
    """Load every tag=value line from all text files in a Text_*.arc archive."""
    arc = ArcFile(path)
    table: dict[str, str] = {}
    for name in arc.names():
        data = arc.read_file(name)
        if data is None:
            continue
        try:
            text = data.decode("utf-8-sig", errors="replace")
        except Exception:
            continue
        for line in text.splitlines():
            eq = line.find("=")
            if eq > 0:
                table[line[:eq].strip()] = line[eq + 1:].strip()
    return table
