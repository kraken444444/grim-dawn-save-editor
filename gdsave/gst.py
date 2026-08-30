"""transfer.gst — the shared transfer stash (and its .cst/.dst siblings).

Layout:
    seed (raw u32 ^ 0x55555555)
    u32 == 2 (format version, encrypted)
    block 18:
        version   u32   (>= 11 since Fangs of Asterkarn: item v2 + page extras)
        unknown   u32   -- XORed against state but does NOT advance it
        mod       ascii string (empty for the main campaign)
        expansion byte
        pages     array of block-0 { width u32, height u32,
                                     items: array of Item + x float + y float,
                                     [v>=11: 5 extra u32] }

Item x/y are floats here (they are ints in the character inventory).
"""

from __future__ import annotations

from .codec import GDFormatError, GDReader, GDWriter
from .gdc import ITEM_V2_BLOCK_VERSION, _read_stash_page, _write_stash_page


def parse_stash(data: bytes) -> dict:
    r = GDReader(data)
    doc: dict = {"seed": r.seed}

    magic = r.read_u32()
    if magic != 2:
        raise GDFormatError(f"bad stash format version {magic} (expected 2)")

    block_id, end = r.begin_block(expected_id=18)
    doc["version"] = r.read_u32()
    v2 = doc["version"] >= ITEM_V2_BLOCK_VERSION
    doc["unknown"] = r.read_u32_no_update()
    doc["mod"] = r.read_str()
    doc["expansion_status"] = r.read_byte()
    doc["pages"] = [_read_stash_page(r, v2, float_xy=True)
                    for _ in range(r.read_u32())]
    r.end_block(18, end)

    if r.remaining():
        raise GDFormatError(f"{r.remaining()} unexpected trailing bytes in stash file")
    return doc


def write_stash(doc: dict) -> bytes:
    w = GDWriter(doc["seed"])
    w.write_u32(2)
    w.begin_block(18)
    w.write_u32(doc["version"])
    v2 = doc["version"] >= ITEM_V2_BLOCK_VERSION
    w.write_u32_no_update(doc["unknown"])
    w.write_str(doc["mod"])
    w.write_byte(doc["expansion_status"])
    w.write_u32(len(doc["pages"]))
    for page in doc["pages"]:
        _write_stash_page(w, page, v2, float_xy=True)
    w.end_block()
    return w.getvalue()


def load_stash(path) -> dict:
    with open(path, "rb") as f:
        doc = parse_stash(f.read())
    doc["_source_path"] = str(path)
    return doc
