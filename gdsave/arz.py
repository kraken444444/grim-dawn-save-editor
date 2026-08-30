"""database.arz reader — the Grim Dawn game database.

Layout (little-endian):
    header:  u16 unknown, u16 version(3),
             u32 record_table_start, u32 record_table_size, u32 record_count,
             u32 string_table_start, u32 string_table_size
    string table: u32 count, then count x (u32 len + ascii bytes)
    record table: per record:
             u32 name_index (into string table)
             u32 type_len + ascii type (record class, e.g. "ArmorProtective_Head")
             u32 offset (data location minus 24)
             u32 compressed_size, u32 decompressed_size
             u32 unknown, u32 unknown2
    record data: LZ4 block-compressed field stream:
             repeat: u16 dtype, u16 count, u32 fieldname_index, count x u32
             dtype 1 = float, 2 = string index, else int
"""

from __future__ import annotations

import struct
from pathlib import Path

import lz4.block

from .codec import GDFormatError


class ArzRecordInfo:
    __slots__ = ("name", "rtype", "offset", "csize", "dsize")

    def __init__(self, name, rtype, offset, csize, dsize):
        self.name = name
        self.rtype = rtype
        self.offset = offset
        self.csize = csize
        self.dsize = dsize


class ArzFile:
    """Random-access reader over one .arz database file."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.data = self.path.read_bytes()
        (unknown, version, rt_start, rt_size, rt_count,
         st_start, st_size) = struct.unpack_from("<HHIIIII", self.data, 0)
        if version != 3:
            raise GDFormatError(f"{self.path.name}: unsupported ARZ version {version}")

        # string table
        pos = st_start
        count = struct.unpack_from("<I", self.data, pos)[0]
        pos += 4
        strings = []
        for _ in range(count):
            n = struct.unpack_from("<I", self.data, pos)[0]
            pos += 4
            strings.append(self.data[pos:pos + n].decode("latin-1"))
            pos += n
        self.strings = strings

        # record table
        pos = rt_start
        records: dict[str, ArzRecordInfo] = {}
        for _ in range(rt_count):
            name_idx = struct.unpack_from("<I", self.data, pos)[0]
            pos += 4
            tlen = struct.unpack_from("<I", self.data, pos)[0]
            pos += 4
            rtype = self.data[pos:pos + tlen].decode("latin-1")
            pos += tlen
            offset, csize, dsize, _, _ = struct.unpack_from("<IIIII", self.data, pos)
            pos += 20
            name = strings[name_idx]
            records[name] = ArzRecordInfo(name, rtype, offset, csize, dsize)
        self.records = records

    def record_names(self):
        return self.records.keys()

    def record_type(self, name: str) -> str | None:
        info = self.records.get(name)
        return info.rtype if info else None

    def read_record(self, name: str) -> dict | None:
        """Decompress and decode a single record into {field: value}."""
        info = self.records.get(name)
        if info is None:
            return None
        raw = lz4.block.decompress(
            self.data[info.offset + 24: info.offset + 24 + info.csize],
            uncompressed_size=info.dsize)
        strings = self.strings
        rec: dict = {"_recordname": name, "_type": info.rtype}
        pos = 0
        n = len(raw)
        while pos < n:
            dtype, count, name_idx = struct.unpack_from("<HHI", raw, pos)
            pos += 8
            vals = struct.unpack_from(f"<{count}I", raw, pos)
            pos += 4 * count
            field = strings[name_idx]
            if dtype == 1:
                out = [struct.unpack("<f", struct.pack("<I", v))[0] for v in vals]
            elif dtype == 2:
                out = [strings[v] if v < len(strings) else "" for v in vals]
            else:
                out = list(vals)
            rec[field] = out[0] if count == 1 else out
        return rec
