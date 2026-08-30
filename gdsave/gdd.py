"""quests.gdd — per-difficulty quest and token state.

Layout:
    seed (raw u32 ^ 0x55555555)
    magic "QSTX", version 0
    file UID (16 bytes)
    blocks until EOF:
      block 10: version(2), tokens: array of ascii strings
      block 11: version(3), quests: array of
          { id1: u32, uid: 16 bytes,
            block 0: tasks: array of
                { id1: u32, uid: 16 bytes,
                  block 0: { state: u32, in_progress: byte,
                             objectives: u32s to end of block } } }

Tokens are the story flags ("difficulty unlocked", "bridge repaired", faction
states...); quest/task states drive the quest log.
"""

from __future__ import annotations

from .codec import GDFormatError, GDReader, GDWriter, magic_u32

GDD_MAGIC = magic_u32("QSTX")


def _read_task(r: GDReader, v4: bool) -> dict:
    """Read one quest task.

    `v4` (quests block version >= 4, game patch 1.2+) adds one byte after
    the in-progress flag.
    """
    task = {"id1": r.read_u32(), "uid": r.read_bytes(16)}
    _, end = r.begin_block(expected_id=0)
    task["state"] = r.read_u32()
    task["in_progress"] = r.read_byte()
    if v4:
        task["unknown_byte"] = r.read_byte()
    rem = end - r.pos
    if rem % 4 != 0:
        raise GDFormatError(f"task objectives region has odd size {rem}")
    task["objectives"] = [r.read_u32() for _ in range(rem // 4)]
    r.end_block(0, end)
    return task


def _write_task(w: GDWriter, task: dict, v4: bool) -> None:
    w.write_u32(task["id1"])
    w.write_bytes(task["uid"])
    w.begin_block(0)
    w.write_u32(task["state"])
    w.write_byte(task["in_progress"])
    if v4:
        w.write_byte(task.get("unknown_byte", 0))
    for v in task["objectives"]:  # written without a count prefix
        w.write_u32(v)
    w.end_block()


def _read_quest(r: GDReader, v4: bool) -> dict:
    quest = {"id1": r.read_u32(), "uid": r.read_bytes(16)}
    _, end = r.begin_block(expected_id=0)
    quest["tasks"] = [_read_task(r, v4) for _ in range(r.read_u32())]
    r.end_block(0, end)
    return quest


def _write_quest(w: GDWriter, quest: dict, v4: bool) -> None:
    w.write_u32(quest["id1"])
    w.write_bytes(quest["uid"])
    w.begin_block(0)
    w.write_u32(len(quest["tasks"]))
    for task in quest["tasks"]:
        _write_task(w, task, v4)
    w.end_block()


def parse_quests(data: bytes) -> dict:
    r = GDReader(data)
    doc: dict = {"seed": r.seed}

    magic = r.read_u32()
    if magic != GDD_MAGIC:
        raise GDFormatError(f"bad magic {magic:#010x} (not a quests.gdd file)")
    version = r.read_u32()
    if version != 0:
        raise GDFormatError(f"unsupported gdd preamble version {version}")
    doc["preamble_version"] = version
    doc["file_uid"] = r.read_bytes(16)

    blocks = []
    while r.remaining() > 0:
        block_id, end = r.begin_block()
        if block_id == 10:
            block = {"id": 10, "version": r.read_u32()}
            block["tokens"] = [r.read_str() for _ in range(r.read_u32())]
        elif block_id == 11:
            block = {"id": 11, "version": r.read_u32()}
            v4 = block["version"] >= 4
            block["quests"] = [_read_quest(r, v4) for _ in range(r.read_u32())]
        else:
            rem = end - r.pos
            if rem % 4 == 0:
                block = {"id": block_id,
                         "_opaque": {"kind": "ints",
                                     "values": [r.read_u32() for _ in range(rem // 4)]}}
            else:
                block = {"id": block_id,
                         "_opaque": {"kind": "bytes", "values": r.read_bytes(rem)}}
        r.end_block(block_id, end)
        blocks.append(block)
    doc["blocks"] = blocks
    return doc


def write_quests(doc: dict) -> bytes:
    w = GDWriter(doc["seed"])
    w.write_u32(GDD_MAGIC)
    w.write_u32(doc["preamble_version"])
    w.write_bytes(doc["file_uid"])

    for block in doc["blocks"]:
        w.begin_block(block["id"])
        if "_opaque" in block:
            if block["_opaque"]["kind"] == "ints":
                for v in block["_opaque"]["values"]:
                    w.write_u32(v)
            else:
                w.write_bytes(bytes(block["_opaque"]["values"]))
        elif block["id"] == 10:
            w.write_u32(block["version"])
            w.write_u32(len(block["tokens"]))
            for t in block["tokens"]:
                w.write_str(t)
        elif block["id"] == 11:
            w.write_u32(block["version"])
            v4 = block["version"] >= 4
            w.write_u32(len(block["quests"]))
            for quest in block["quests"]:
                _write_quest(w, quest, v4)
        w.end_block()
    return w.getvalue()


def load_quests(path) -> dict:
    with open(path, "rb") as f:
        doc = parse_quests(f.read())
    doc["_source_path"] = str(path)
    return doc


def get_tokens(doc: dict) -> list[str] | None:
    for block in doc["blocks"]:
        if block["id"] == 10:
            return block["tokens"]
    return None
