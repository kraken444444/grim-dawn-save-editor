"""player.gdc — the Grim Dawn character file.

The file is a sequence of checksummed, encrypted blocks (see codec.py).
Each block has a numeric id and its own version field; newer game patches
bump block versions and append fields.

The parsed representation is a plain dict tree ("character document"):

    {
      "seed": int,                     # encryption seed (reused on write)
      "preamble_version": int,
      "header": {...},                 # name, class tag, level, hardcore...
      "data_version": int,             # 6/7/8 known
      "mystery": bytes(16),
      "blocks": [ {"id": N, ...}, ...] # in original file order
    }

Every block reader has a matching writer; writing an unmodified document
reproduces the original file byte for byte, which the test harness verifies
against real save files.

Unknown trailing data (a newer patch appending fields) is captured into
"_extra": {"kind": "ints"|"bytes", "values": [...]} so files still round-trip;
"ints" survives edits made earlier in the file, "bytes" is only safe on
otherwise untouched files (the editor refuses risky writes in that case).
Unknown whole blocks are captured the same way under "_opaque".
"""

from __future__ import annotations

from .codec import GDFormatError, GDReader, GDWriter, magic_u32

GDC_MAGIC = magic_u32("GDCX")
KNOWN_DATA_VERSIONS = {6, 7, 8}

# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _read_extra(r: GDReader, end: int) -> dict | None:
    """Capture unparsed trailing bytes of a block (newer-patch fields)."""
    rem = end - r.pos
    if rem == 0:
        return None
    if rem < 0:
        raise GDFormatError(f"parser overran block by {-rem} bytes")
    if rem % 4 == 0:
        return {"kind": "ints", "values": [r.read_u32() for _ in range(rem // 4)]}
    return {"kind": "bytes", "values": r.read_bytes(rem)}


def _write_extra(w: GDWriter, extra: dict | None) -> None:
    if not extra:
        return
    if extra["kind"] == "ints":
        for v in extra["values"]:
            w.write_u32(v)
    else:
        w.write_bytes(bytes(extra["values"]))


def has_unsafe_extras(doc: dict) -> list[str]:
    """Return descriptions of any byte-granularity opaque data in the document.

    Such data only survives a byte-identical prefix; the editor uses this to
    refuse writes after edits when present.
    """
    problems = []
    for block in doc["blocks"]:
        extra = block.get("_extra")
        if extra and extra["kind"] == "bytes":
            problems.append(f"block {block['id']} has {len(extra['values'])} unknown raw bytes")
        opaque = block.get("_opaque")
        if opaque and opaque["kind"] == "bytes":
            problems.append(f"unknown block {block['id']} stored as raw bytes")
    return problems


def _read_uid(r: GDReader) -> bytes:
    return r.read_bytes(16)


def _read_uid_list(r: GDReader) -> list[bytes]:
    return [_read_uid(r) for _ in range(r.read_u32())]


def _write_uid_list(w: GDWriter, uids: list[bytes]) -> None:
    w.write_u32(len(uids))
    for u in uids:
        w.write_bytes(u)


# ---------------------------------------------------------------------------
# items (shared with stash formats)
# ---------------------------------------------------------------------------

def read_item(r: GDReader, v2: bool = False) -> dict:
    """Read one item.

    `v2` is the Fangs of Asterkarn layout (container block version >= 11):
    four extra u32 fields in the numeric tail. The stack count was verified
    empirically (stacked potions/oils) to sit at tail index 5 in v2 files;
    the four new fields have been observed only as zeros so far.
    """
    item = {
        "basename": r.read_str(),
        "prefix_name": r.read_str(),
        "suffix_name": r.read_str(),
        "modifier_name": r.read_str(),
        "transmute_name": r.read_str(),
        "seed": r.read_u32(),
        "relic_name": r.read_str(),
        "relic_bonus": r.read_str(),
        "relic_seed": r.read_u32(),
        "augment_name": r.read_str(),
        "unknown": r.read_u32(),
        "augment_seed": r.read_u32(),
        "relic_completion_level": r.read_u32(),
    }
    if v2:
        item["unknown2"] = r.read_u32()
        item["unknown3"] = r.read_u32()
        item["stack_count"] = r.read_u32()
        item["unknown4"] = r.read_u32()
        item["unknown5"] = r.read_u32()
    else:
        item["stack_count"] = r.read_u32()
    return item


def write_item(w: GDWriter, item: dict, v2: bool = False) -> None:
    w.write_str(item["basename"])
    w.write_str(item["prefix_name"])
    w.write_str(item["suffix_name"])
    w.write_str(item["modifier_name"])
    w.write_str(item["transmute_name"])
    w.write_u32(item["seed"])
    w.write_str(item["relic_name"])
    w.write_str(item["relic_bonus"])
    w.write_u32(item["relic_seed"])
    w.write_str(item["augment_name"])
    w.write_u32(item["unknown"])
    w.write_u32(item["augment_seed"])
    w.write_u32(item["relic_completion_level"])
    if v2:
        w.write_u32(item.get("unknown2", 0))
        w.write_u32(item.get("unknown3", 0))
        w.write_u32(item["stack_count"])
        w.write_u32(item.get("unknown4", 0))
        w.write_u32(item.get("unknown5", 0))
    else:
        w.write_u32(item["stack_count"])


def new_item(basename: str, seed: int, **kwargs) -> dict:
    """A blank item dict with sensible defaults."""
    item = {
        "basename": basename,
        "prefix_name": "",
        "suffix_name": "",
        "modifier_name": "",
        "transmute_name": "",
        "seed": seed,
        "relic_name": "",
        "relic_bonus": "",
        "relic_seed": 0,
        "augment_name": "",
        "unknown": 0,
        "augment_seed": 0,
        "relic_completion_level": 0,
        "stack_count": 1,
    }
    item.update(kwargs)
    return item


# ---------------------------------------------------------------------------
# block 1: character info
# ---------------------------------------------------------------------------

def _read_block1(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["in_main_quest"] = r.read_bool()
    b["has_been_in_game"] = r.read_bool()
    b["last_difficulty"] = r.read_byte()
    b["greatest_difficulty"] = r.read_byte()
    b["iron"] = r.read_u32()
    b["greatest_survival_difficulty"] = r.read_byte()
    b["tributes"] = r.read_u32()
    b["ui_compass_state"] = r.read_byte()
    if 2 <= b["version"] <= 4:
        b["always_show_loot"] = r.read_u32()
    b["show_skill_help"] = r.read_bool()
    b["alt_weapon_set"] = r.read_bool()
    b["alt_weapon_set_enabled"] = r.read_bool()
    b["player_texture"] = r.read_str()
    if b["version"] >= 5:
        n = r.read_u32()
        b["loot_filters"] = list(r.read_bytes(n))
    return b


def _write_block1(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_bool(b["in_main_quest"])
    w.write_bool(b["has_been_in_game"])
    w.write_byte(b["last_difficulty"])
    w.write_byte(b["greatest_difficulty"])
    w.write_u32(b["iron"])
    w.write_byte(b["greatest_survival_difficulty"])
    w.write_u32(b["tributes"])
    w.write_byte(b["ui_compass_state"])
    if 2 <= b["version"] <= 4:
        w.write_u32(b["always_show_loot"])
    w.write_bool(b["show_skill_help"])
    w.write_bool(b["alt_weapon_set"])
    w.write_bool(b["alt_weapon_set_enabled"])
    w.write_str(b["player_texture"])
    if b["version"] >= 5:
        w.write_u32(len(b["loot_filters"]))
        w.write_bytes(bytes(b["loot_filters"]))


# ---------------------------------------------------------------------------
# block 2: bio / attributes
# ---------------------------------------------------------------------------

def _read_block2(r: GDReader, end: int) -> dict:
    return {
        "version": r.read_u32(),
        "level_in_bio": r.read_u32(),
        "experience": r.read_u32(),
        "attribute_points": r.read_u32(),
        "skill_points": r.read_u32(),
        "devotion_points": r.read_u32(),
        "total_devotion_unlocked": r.read_u32(),
        "physique": r.read_float(),
        "cunning": r.read_float(),
        "spirit": r.read_float(),
        "health": r.read_float(),
        "energy": r.read_float(),
    }


def _write_block2(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_u32(b["level_in_bio"])
    w.write_u32(b["experience"])
    w.write_u32(b["attribute_points"])
    w.write_u32(b["skill_points"])
    w.write_u32(b["devotion_points"])
    w.write_u32(b["total_devotion_unlocked"])
    w.write_float(b["physique"])
    w.write_float(b["cunning"])
    w.write_float(b["spirit"])
    w.write_float(b["health"])
    w.write_float(b["energy"])


# ---------------------------------------------------------------------------
# block 3: inventory + equipment
# ---------------------------------------------------------------------------

# Container block version at which the FoA item layout (and stash page
# trailer fields) appear.
ITEM_V2_BLOCK_VERSION = 11


def _read_inv_item(r: GDReader, v2: bool) -> dict:
    item = read_item(r, v2)
    item["x"] = r.read_u32()
    item["y"] = r.read_u32()
    return item


def _write_inv_item(w: GDWriter, item: dict, v2: bool) -> None:
    write_item(w, item, v2)
    w.write_u32(item["x"])
    w.write_u32(item["y"])


def _read_equip_item(r: GDReader, v2: bool) -> dict:
    item = read_item(r, v2)
    item["attached"] = r.read_bool()
    return item


def _write_equip_item(w: GDWriter, item: dict, v2: bool) -> None:
    write_item(w, item, v2)
    w.write_bool(item["attached"])


def _read_block3(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    v2 = b["version"] >= ITEM_V2_BLOCK_VERSION
    b["has_data"] = r.read_bool()
    if not b["has_data"]:
        return b
    sack_count = r.read_u32()
    b["focused_sack"] = r.read_u32()
    b["selected_sack"] = r.read_u32()
    sacks = []
    for _ in range(sack_count):
        _, sub_end = r.begin_block(expected_id=0)
        sack = {"unused": r.read_bool(),
                "items": [_read_inv_item(r, v2) for _ in range(r.read_u32())]}
        r.end_block(0, sub_end)
        sacks.append(sack)
    b["sacks"] = sacks
    b["use_alt_weaponset"] = r.read_bool()
    b["equipment"] = [_read_equip_item(r, v2) for _ in range(12)]
    weapon_sets = []
    for _ in range(2):
        ws = {"unused": r.read_bool(),
              "items": [_read_equip_item(r, v2) for _ in range(2)]}
        weapon_sets.append(ws)
    b["weapon_sets"] = weapon_sets
    return b


def _write_block3(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    v2 = b["version"] >= ITEM_V2_BLOCK_VERSION
    w.write_bool(b["has_data"])
    if not b["has_data"]:
        return
    w.write_u32(len(b["sacks"]))
    w.write_u32(b["focused_sack"])
    w.write_u32(b["selected_sack"])
    for sack in b["sacks"]:
        w.begin_block(0)
        w.write_bool(sack["unused"])
        w.write_u32(len(sack["items"]))
        for item in sack["items"]:
            _write_inv_item(w, item, v2)
        w.end_block()
    w.write_bool(b["use_alt_weaponset"])
    assert len(b["equipment"]) == 12
    for item in b["equipment"]:
        _write_equip_item(w, item, v2)
    for ws in b["weapon_sets"]:
        w.write_bool(ws["unused"])
        assert len(ws["items"]) == 2
        for item in ws["items"]:
            _write_equip_item(w, item, v2)


# ---------------------------------------------------------------------------
# block 4: personal (character) stash
# ---------------------------------------------------------------------------

def _read_stash_page(r: GDReader, v2: bool, float_xy: bool = False) -> dict:
    _, sub_end = r.begin_block(expected_id=0)
    page = {"width": r.read_u32(), "height": r.read_u32()}
    items = []
    for _ in range(r.read_u32()):
        item = read_item(r, v2)
        if float_xy:
            item["x"] = r.read_float()
            item["y"] = r.read_float()
        else:
            item["x"] = r.read_u32()
            item["y"] = r.read_u32()
        items.append(item)
    page["items"] = items
    if v2:
        # Five trailing u32 fields per page since FoA (observed all-zero).
        page["extra"] = [r.read_u32() for _ in range(5)]
    r.end_block(0, sub_end)
    return page


def _write_stash_page(w: GDWriter, page: dict, v2: bool, float_xy: bool = False) -> None:
    w.begin_block(0)
    w.write_u32(page["width"])
    w.write_u32(page["height"])
    w.write_u32(len(page["items"]))
    for item in page["items"]:
        write_item(w, item, v2)
        if float_xy:
            w.write_float(item["x"])
            w.write_float(item["y"])
        else:
            w.write_u32(item["x"])
            w.write_u32(item["y"])
    if v2:
        for v in page.get("extra", [0, 0, 0, 0, 0]):
            w.write_u32(v)
    w.end_block()


def _read_block4(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    v2 = b["version"] >= ITEM_V2_BLOCK_VERSION
    # Stash page item coordinates are floats (verified against real saves),
    # unlike inventory sacks which use ints.
    b["pages"] = [_read_stash_page(r, v2, float_xy=True) for _ in range(r.read_u32())]
    return b


def _write_block4(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    v2 = b["version"] >= ITEM_V2_BLOCK_VERSION
    w.write_u32(len(b["pages"]))
    for page in b["pages"]:
        _write_stash_page(w, page, v2, float_xy=True)


# ---------------------------------------------------------------------------
# blocks 5/6/7/17: respawn / teleporter / marker / shrine UID lists
# ---------------------------------------------------------------------------

def _read_block5(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["spawn_points"] = [_read_uid_list(r) for _ in range(3)]
    b["current_respawn"] = [_read_uid(r) for _ in range(3)]
    return b


def _write_block5(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    for lst in b["spawn_points"]:
        _write_uid_list(w, lst)
    for uid in b["current_respawn"]:
        w.write_bytes(uid)


def _read_block6(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["teleporter_points"] = [_read_uid_list(r) for _ in range(3)]
    return b


def _write_block6(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    for lst in b["teleporter_points"]:
        _write_uid_list(w, lst)


def _read_block7(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["markers"] = [_read_uid_list(r) for _ in range(3)]
    return b


def _write_block7(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    for lst in b["markers"]:
        _write_uid_list(w, lst)


def _read_block17(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["shrines"] = [_read_uid_list(r) for _ in range(6)]
    return b


def _write_block17(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    for lst in b["shrines"]:
        _write_uid_list(w, lst)


# ---------------------------------------------------------------------------
# block 8: skills
# ---------------------------------------------------------------------------

# Block 8 version at which skill entries gain an extra byte after `enabled`
# (Fangs of Asterkarn; observed only as zero).
SKILL_V2_BLOCK_VERSION = 8


def _read_skill(r: GDReader, v2: bool) -> dict:
    s = {
        "skill_name": r.read_str(),
        "level": r.read_u32(),
        "enabled": r.read_bool(),
    }
    if v2:
        s["unknown_byte"] = r.read_byte()
    s.update({
        "devotion_level": r.read_u32(),
        "devotion_experience": r.read_u32(),
        "sublevel": r.read_u32(),
        "skill_active": r.read_bool(),
        "skill_transition": r.read_bool(),
        "autocast_skill_name": r.read_str(),
        "autocast_controller_name": r.read_str(),
    })
    return s


def _write_skill(w: GDWriter, s: dict, v2: bool) -> None:
    w.write_str(s["skill_name"])
    w.write_u32(s["level"])
    w.write_bool(s["enabled"])
    if v2:
        w.write_byte(s.get("unknown_byte", 0))
    w.write_u32(s["devotion_level"])
    w.write_u32(s["devotion_experience"])
    w.write_u32(s["sublevel"])
    w.write_bool(s["skill_active"])
    w.write_bool(s["skill_transition"])
    w.write_str(s["autocast_skill_name"])
    w.write_str(s["autocast_controller_name"])


def blank_skill(skill_name: str, level: int = 1) -> dict:
    return {
        "skill_name": skill_name,
        "level": level,
        "enabled": True,
        "devotion_level": 0,
        "devotion_experience": 0,
        "sublevel": 0,
        "skill_active": False,
        "skill_transition": False,
        "autocast_skill_name": "",
        "autocast_controller_name": "",
    }


def _read_item_skill(r: GDReader) -> dict:
    return {
        "skill_name": r.read_str(),
        "autocast_skill_name": r.read_str(),
        "autocast_controller_name": r.read_str(),
        "unknown_bytes": r.read_bytes(4),
        "unknown": r.read_str(),
    }


def _write_item_skill(w: GDWriter, s: dict) -> None:
    w.write_str(s["skill_name"])
    w.write_str(s["autocast_skill_name"])
    w.write_str(s["autocast_controller_name"])
    w.write_bytes(bytes(s["unknown_bytes"]))
    w.write_str(s["unknown"])


def _read_block8(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    v2 = b["version"] >= SKILL_V2_BLOCK_VERSION
    b["skills"] = [_read_skill(r, v2) for _ in range(r.read_u32())]
    b["masteries_allowed"] = r.read_u32()
    b["skill_points_reclaimed"] = r.read_u32()
    b["devotion_points_reclaimed"] = r.read_u32()
    b["item_skills"] = [_read_item_skill(r) for _ in range(r.read_u32())]
    if b["version"] >= 6:
        b["unk1"] = r.read_u32()
    return b


def _write_block8(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    v2 = b["version"] >= SKILL_V2_BLOCK_VERSION
    w.write_u32(len(b["skills"]))
    for s in b["skills"]:
        _write_skill(w, s, v2)
    w.write_u32(b["masteries_allowed"])
    w.write_u32(b["skill_points_reclaimed"])
    w.write_u32(b["devotion_points_reclaimed"])
    w.write_u32(len(b["item_skills"]))
    for s in b["item_skills"]:
        _write_item_skill(w, s)
    if b["version"] >= 6:
        w.write_u32(b["unk1"])


# ---------------------------------------------------------------------------
# block 10: quest tokens per difficulty
# ---------------------------------------------------------------------------

def _read_block10(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["tokens_per_difficulty"] = [
        [r.read_str() for _ in range(r.read_u32())] for _ in range(3)]
    return b


def _write_block10(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    for tokens in b["tokens_per_difficulty"]:
        w.write_u32(len(tokens))
        for t in tokens:
            w.write_str(t)


# ---------------------------------------------------------------------------
# block 12: lore notes
# ---------------------------------------------------------------------------

def _read_block12(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["lore_item_names"] = [r.read_str() for _ in range(r.read_u32())]
    return b


def _write_block12(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_u32(len(b["lore_item_names"]))
    for s in b["lore_item_names"]:
        w.write_str(s)


# ---------------------------------------------------------------------------
# block 13: factions
# ---------------------------------------------------------------------------

def _read_block13(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["my_faction"] = r.read_u32()
    factions = []
    for _ in range(r.read_u32()):
        factions.append({
            "changed": r.read_bool(),
            "unlocked": r.read_bool(),
            "value": r.read_float(),
            "positive_boost": r.read_float(),
            "negative_boost": r.read_float(),
        })
    b["factions"] = factions
    return b


def _write_block13(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_u32(b["my_faction"])
    w.write_u32(len(b["factions"]))
    for f in b["factions"]:
        w.write_bool(f["changed"])
        w.write_bool(f["unlocked"])
        w.write_float(f["value"])
        w.write_float(f["positive_boost"])
        w.write_float(f["negative_boost"])


# ---------------------------------------------------------------------------
# block 14: UI state (hotbar etc.)
# ---------------------------------------------------------------------------

def _read_hotslot(r: GDReader) -> dict:
    slot_type = r.read_u32()
    slot = {"type": slot_type}
    if slot_type == 0:
        slot["skill_name"] = r.read_str()
        slot["is_item_skill"] = r.read_bool()
        slot["item_name"] = r.read_str()
        slot["item_equip_location"] = r.read_u32()
    elif slot_type == 4:
        slot["item_name"] = r.read_str()
        slot["bitmap_up"] = r.read_str()
        slot["bitmap_down"] = r.read_str()
        slot["default_text"] = r.read_wstr()
    return slot


def _write_hotslot(w: GDWriter, slot: dict) -> None:
    w.write_u32(slot["type"])
    if slot["type"] == 0:
        w.write_str(slot["skill_name"])
        w.write_bool(slot["is_item_skill"])
        w.write_str(slot["item_name"])
        w.write_u32(slot["item_equip_location"])
    elif slot["type"] == 4:
        w.write_str(slot["item_name"])
        w.write_str(slot["bitmap_up"])
        w.write_str(slot["bitmap_down"])
        w.write_wstr(slot["default_text"])


def _read_block14(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["equipment_selection"] = r.read_bool()
    b["skill_window_selection"] = r.read_u32()
    b["skill_setting_valid"] = r.read_bool()
    b["skill_sets"] = [{
        "primary_skill": r.read_str(),
        "secondary_skill": r.read_str(),
        "skill_active": r.read_bool(),
    } for _ in range(5)]
    if b["version"] >= 7:
        # Verified against real saves: bank-count and slots-per-bank
        # (a character with a transformation form has 2 hotbar banks, and the
        # second bank carries one extra slot). The only field after the slots
        # is the camera float, so read slots until exactly 4 bytes remain.
        b["hotslot_banks"] = r.read_u32()
        b["slots_per_bank"] = r.read_u32()
        b["unk4"] = r.read_u32()
        b["hotslots"] = []
        while end - r.pos > 4:
            b["hotslots"].append(_read_hotslot(r))
        b["camera_distance"] = r.read_float()
        return b
    slot_count = 36 if b["version"] == 4 else 46
    b["hotslots"] = [_read_hotslot(r) for _ in range(slot_count)]
    b["camera_distance"] = r.read_float()
    if b["version"] == 6:
        b["unk1"] = r.read_u32()
    return b


def _write_block14(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_bool(b["equipment_selection"])
    w.write_u32(b["skill_window_selection"])
    w.write_bool(b["skill_setting_valid"])
    for ss in b["skill_sets"]:
        w.write_str(ss["primary_skill"])
        w.write_str(ss["secondary_skill"])
        w.write_bool(ss["skill_active"])
    if b["version"] >= 7:
        w.write_u32(b["hotslot_banks"])
        w.write_u32(b["slots_per_bank"])
        w.write_u32(b["unk4"])
    for slot in b["hotslots"]:
        _write_hotslot(w, slot)
    w.write_float(b["camera_distance"])
    if b["version"] == 6:
        w.write_u32(b["unk1"])


# ---------------------------------------------------------------------------
# block 15: tutorials
# ---------------------------------------------------------------------------

def _read_block15(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["tutorials_unlocked"] = [r.read_u32() for _ in range(r.read_u32())]
    return b


def _write_block15(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_u32(len(b["tutorials_unlocked"]))
    for v in b["tutorials_unlocked"]:
        w.write_u32(v)


# ---------------------------------------------------------------------------
# block 16: play statistics
# ---------------------------------------------------------------------------

def _read_block16(r: GDReader, end: int) -> dict:
    b = {"version": r.read_u32()}
    b["playtime_seconds"] = r.read_u32()
    b["death_count"] = r.read_u32()
    b["kill_count"] = r.read_u32()
    b["experience_from_kills"] = r.read_u32()
    b["health_potions_used"] = r.read_u32()
    b["energy_potions_used"] = r.read_u32()
    b["max_level"] = r.read_u32()
    b["hits_received"] = r.read_u32()
    b["hits_inflicted"] = r.read_u32()
    b["crits_inflicted"] = r.read_u32()
    b["crits_received"] = r.read_u32()
    b["greatest_damage_done"] = r.read_float()
    b["greatest_monster_killed"] = [{
        "name": r.read_str(),
        "level": r.read_u32(),
        "life_mana": r.read_u32(),
        "last_monster_hit": r.read_str(),
        "last_monster_hit_by": r.read_str(),
    } for _ in range(3)]
    b["champion_kills"] = r.read_u32()
    b["last_monster_hit_DA"] = r.read_float()
    b["last_monster_hit_OA"] = r.read_float()
    b["greatest_damage_received"] = r.read_float()
    b["hero_kills"] = r.read_u32()
    b["items_crafted"] = r.read_u32()
    b["relics_crafted"] = r.read_u32()
    b["tier2_relics_crafted"] = r.read_u32()
    b["tier3_relics_crafted"] = r.read_u32()
    b["devotion_shrines_unlocked"] = r.read_u32()
    b["one_shot_chests_unlocked"] = r.read_u32()
    b["lore_notes_collected"] = r.read_u32()
    b["boss_kills"] = [r.read_u32() for _ in range(3)]
    b["survival_greatest_wave"] = r.read_u32()
    b["survival_greatest_score"] = r.read_u32()
    b["survival_defense_built"] = r.read_u32()
    b["survival_powerups_activated"] = r.read_u32()
    if b["version"] >= 11:
        b["skills_map"] = [{
            "skill_name": r.read_str(),
            "level": r.read_u32(),
        } for _ in range(r.read_u32())]
        b["endless_souls"] = r.read_u32()
        b["endless_essence"] = r.read_u32()
        b["difficulty_skip"] = r.read_byte()
    b["unique_items_found"] = r.read_u32()
    b["randomized_items_found"] = r.read_u32()
    if b["version"] >= 12:
        b["unk_v12_a"] = r.read_u32()
        b["unk_v12_b"] = r.read_u32()
    return b


def _write_block16(w: GDWriter, b: dict) -> None:
    w.write_u32(b["version"])
    w.write_u32(b["playtime_seconds"])
    w.write_u32(b["death_count"])
    w.write_u32(b["kill_count"])
    w.write_u32(b["experience_from_kills"])
    w.write_u32(b["health_potions_used"])
    w.write_u32(b["energy_potions_used"])
    w.write_u32(b["max_level"])
    w.write_u32(b["hits_received"])
    w.write_u32(b["hits_inflicted"])
    w.write_u32(b["crits_inflicted"])
    w.write_u32(b["crits_received"])
    w.write_float(b["greatest_damage_done"])
    for m in b["greatest_monster_killed"]:
        w.write_str(m["name"])
        w.write_u32(m["level"])
        w.write_u32(m["life_mana"])
        w.write_str(m["last_monster_hit"])
        w.write_str(m["last_monster_hit_by"])
    w.write_u32(b["champion_kills"])
    w.write_float(b["last_monster_hit_DA"])
    w.write_float(b["last_monster_hit_OA"])
    w.write_float(b["greatest_damage_received"])
    w.write_u32(b["hero_kills"])
    w.write_u32(b["items_crafted"])
    w.write_u32(b["relics_crafted"])
    w.write_u32(b["tier2_relics_crafted"])
    w.write_u32(b["tier3_relics_crafted"])
    w.write_u32(b["devotion_shrines_unlocked"])
    w.write_u32(b["one_shot_chests_unlocked"])
    w.write_u32(b["lore_notes_collected"])
    for v in b["boss_kills"]:
        w.write_u32(v)
    w.write_u32(b["survival_greatest_wave"])
    w.write_u32(b["survival_greatest_score"])
    w.write_u32(b["survival_defense_built"])
    w.write_u32(b["survival_powerups_activated"])
    if b["version"] >= 11:
        w.write_u32(len(b["skills_map"]))
        for s in b["skills_map"]:
            w.write_str(s["skill_name"])
            w.write_u32(s["level"])
        w.write_u32(b["endless_souls"])
        w.write_u32(b["endless_essence"])
        w.write_byte(b["difficulty_skip"])
    w.write_u32(b["unique_items_found"])
    w.write_u32(b["randomized_items_found"])
    if b["version"] >= 12:
        w.write_u32(b.get("unk_v12_a", 0))
        w.write_u32(b.get("unk_v12_b", 0))


# ---------------------------------------------------------------------------
# top level
# ---------------------------------------------------------------------------

_BLOCK_READERS = {
    1: _read_block1, 2: _read_block2, 3: _read_block3, 4: _read_block4,
    5: _read_block5, 6: _read_block6, 7: _read_block7, 8: _read_block8,
    10: _read_block10, 12: _read_block12, 13: _read_block13, 14: _read_block14,
    15: _read_block15, 16: _read_block16, 17: _read_block17,
}

_BLOCK_WRITERS = {
    1: _write_block1, 2: _write_block2, 3: _write_block3, 4: _write_block4,
    5: _write_block5, 6: _write_block6, 7: _write_block7, 8: _write_block8,
    10: _write_block10, 12: _write_block12, 13: _write_block13, 14: _write_block14,
    15: _write_block15, 16: _write_block16, 17: _write_block17,
}


def parse_character(data: bytes) -> dict:
    r = GDReader(data)
    doc: dict = {"seed": r.seed}

    magic = r.read_u32()
    if magic != GDC_MAGIC:
        raise GDFormatError(f"bad magic {magic:#010x} (not a player.gdc file)")
    doc["preamble_version"] = r.read_u32()

    doc["header"] = {
        "character_name": r.read_wstr(),
        "male": r.read_bool(),
        "player_class_tag": r.read_str(),
        "character_level": r.read_u32(),
        "hardcore": r.read_bool(),
        "expansion_status": r.read_byte(),
    }
    r.verify_checksum()

    doc["data_version"] = r.read_u32()
    doc["mystery"] = r.read_bytes(16)

    blocks = []
    while r.remaining() > 0:
        block_id, end = r.begin_block()
        reader = _BLOCK_READERS.get(block_id)
        if reader is not None:
            start_pos = r.pos
            try:
                block = reader(r, end)
            except GDFormatError:
                raise
            if r.pos > end:
                raise GDFormatError(
                    f"block {block_id}: parser overran block end by {r.pos - end} bytes")
            block["_extra"] = _read_extra(r, end)
            if block["_extra"] is None:
                del block["_extra"]
        else:
            # Unknown block: keep it opaque but round-trippable.
            r.pos = r.pos  # (position already at payload start)
            rem = end - r.pos
            if rem % 4 == 0:
                block = {"_opaque": {"kind": "ints",
                                     "values": [r.read_u32() for _ in range(rem // 4)]}}
            else:
                block = {"_opaque": {"kind": "bytes", "values": r.read_bytes(rem)}}
        block["id"] = block_id
        r.end_block(block_id, end)
        blocks.append(block)
    doc["blocks"] = blocks
    return doc


def write_character(doc: dict) -> bytes:
    w = GDWriter(doc["seed"])
    w.write_u32(GDC_MAGIC)
    w.write_u32(doc["preamble_version"])

    h = doc["header"]
    w.write_wstr(h["character_name"])
    w.write_bool(h["male"])
    w.write_str(h["player_class_tag"])
    w.write_u32(h["character_level"])
    w.write_bool(h["hardcore"])
    w.write_byte(h["expansion_status"])
    w.write_checksum()

    w.write_u32(doc["data_version"])
    w.write_bytes(doc["mystery"])

    for block in doc["blocks"]:
        w.begin_block(block["id"])
        if "_opaque" in block:
            _write_extra(w, block["_opaque"])
        else:
            _BLOCK_WRITERS[block["id"]](w, block)
            _write_extra(w, block.get("_extra"))
        w.end_block()
    return w.getvalue()


def load_character(path) -> dict:
    with open(path, "rb") as f:
        doc = parse_character(f.read())
    doc["_source_path"] = str(path)
    return doc


def get_block(doc: dict, block_id: int) -> dict | None:
    for block in doc["blocks"]:
        if block["id"] == block_id:
            return block
    return None
