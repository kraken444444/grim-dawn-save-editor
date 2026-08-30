"""formulas.gst — learned crafting blueprints.

Unlike the other save files this one is NOT encrypted. It is a tagged
key/value stream:

    [u32 len]"begin_block"     u32 0xB01DFACE
    [u32 len]"formulasVersion" u32 (3)
    [u32 len]"numEntries"      u32 N
    [u32 len]"expansionStatus" byte
    N x:
      [u32 len]"itemName"     [u32 len]<blueprint record path>
      [u32 len]"formulaRead"  u32 (0/1: seen in the blueprint window yet)
    [u32 len]"end_block"       u32 0xDEADC0DE
"""

from __future__ import annotations

import struct

from .codec import GDFormatError

BEGIN_MAGIC = 0xB01DFACE
END_MAGIC = 0xDEADC0DE


class _Reader:
    def __init__(self, data: bytes):
        self.data = data
        self.pos = 0

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return v

    def byte(self) -> int:
        v = self.data[self.pos]
        self.pos += 1
        return v

    def string(self) -> str:
        n = self.u32()
        if self.pos + n > len(self.data):
            raise GDFormatError(f"formulas string overruns file at {self.pos}")
        s = self.data[self.pos:self.pos + n].decode("latin-1")
        self.pos += n
        return s


def parse_formulas(data: bytes) -> dict:
    r = _Reader(data)
    doc: dict = {"entries": []}
    if r.string() != "begin_block" or r.u32() != BEGIN_MAGIC:
        raise GDFormatError("not a formulas file (missing begin_block)")
    while r.pos < len(data):
        key = r.string()
        if key == "formulasVersion":
            doc["version"] = r.u32()
        elif key == "numEntries":
            doc["num_entries"] = r.u32()
        elif key == "expansionStatus":
            doc["expansion_status"] = r.byte()
        elif key == "itemName":
            doc["entries"].append({"item_name": r.string(), "formula_read": 0})
        elif key == "formulaRead":
            doc["entries"][-1]["formula_read"] = r.u32()
        elif key == "end_block":
            if r.u32() != END_MAGIC:
                raise GDFormatError("bad end_block magic in formulas file")
            break
        else:
            raise GDFormatError(f"unknown formulas key {key!r} at {r.pos}")
    if r.pos != len(data):
        raise GDFormatError("trailing bytes after formulas end_block")
    if doc.get("num_entries") != len(doc["entries"]):
        raise GDFormatError("formulas numEntries does not match entry count")
    return doc


def write_formulas(doc: dict) -> bytes:
    out = bytearray()

    def w_str(s: str) -> None:
        b = s.encode("latin-1")
        out.extend(struct.pack("<I", len(b)))
        out.extend(b)

    def w_u32(v: int) -> None:
        out.extend(struct.pack("<I", v & 0xFFFFFFFF))

    w_str("begin_block"); w_u32(BEGIN_MAGIC)
    w_str("formulasVersion"); w_u32(doc["version"])
    w_str("numEntries"); w_u32(len(doc["entries"]))
    w_str("expansionStatus"); out.append(doc["expansion_status"])
    for e in doc["entries"]:
        w_str("itemName"); w_str(e["item_name"])
        w_str("formulaRead"); w_u32(e["formula_read"])
    w_str("end_block"); w_u32(END_MAGIC)
    return bytes(out)


def load_formulas(path) -> dict:
    with open(path, "rb") as f:
        doc = parse_formulas(f.read())
    doc["_source_path"] = str(path)
    return doc


def known_records(doc: dict) -> set[str]:
    return {e["item_name"] for e in doc["entries"]}


def learn(doc: dict, record: str) -> bool:
    """Add a blueprint record if not already known. Returns True if added."""
    if record in known_records(doc):
        return False
    doc["entries"].append({"item_name": record, "formula_read": 1})
    return True
