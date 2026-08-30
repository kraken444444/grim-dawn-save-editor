"""High-level editing operations on parsed save documents.

Every function edits the parsed dict tree in place; writing back to disk is
the caller's job (the GUI always backs up first).
"""

from __future__ import annotations

import random
import re

from . import gdc

EQUIPMENT_SLOTS = [
    "Head", "Amulet", "Chest", "Legs", "Feet", "Hands",
    "Ring 1", "Ring 2", "Belt", "Shoulders", "Medal", "Relic",
]

DIFFICULTIES = ["Normal", "Elite", "Ultimate"]

# The first skill entries are engine defaults (attack, move-to, potions...)
# and must never be removed.
DEFAULT_SKILL_PREFIX = "records/skills/default/"
DEVOTION_PREFIX = "records/skills/devotion/"


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def block(doc: dict, block_id: int) -> dict:
    b = gdc.get_block(doc, block_id)
    if b is None:
        raise ValueError(f"save file has no block {block_id}")
    return b


def new_seed() -> int:
    return random.randrange(0, 2**31)


# ---------------------------------------------------------------------------
# character basics
# ---------------------------------------------------------------------------

def set_level(doc: dict, db, level: int) -> None:
    """Set character level, matching XP and granting/removing the point delta."""
    level = max(1, min(level, db.playerlevels["max_level"]))
    b2 = block(doc, 2)
    old_level = b2["level_in_bio"]
    b2["level_in_bio"] = level
    doc["header"]["character_level"] = level
    b2["experience"] = db.xp_for_level(level)

    attr_delta = db.total_attribute_points(level) - db.total_attribute_points(old_level)
    skill_delta = db.total_skill_points(level) - db.total_skill_points(old_level)
    b2["attribute_points"] = max(0, b2["attribute_points"] + attr_delta)
    b2["skill_points"] = max(0, b2["skill_points"] + skill_delta)

    b16 = gdc.get_block(doc, 16)
    if b16 is not None:
        b16["max_level"] = max(b16.get("max_level", 0), level)


def set_devotion_points(doc: dict, db, total: int) -> None:
    """Set total earned devotion points; unspent = total - currently spent."""
    total = max(0, min(total, db.playerlevels["max_devotion"]))
    b2 = block(doc, 2)
    spent = count_devotion_spent(doc)
    b2["total_devotion_unlocked"] = max(total, spent)
    b2["devotion_points"] = max(0, total - spent)


def count_devotion_spent(doc: dict) -> int:
    b8 = block(doc, 8)
    return sum(1 for s in b8["skills"]
               if s["skill_name"].startswith(DEVOTION_PREFIX) and s["level"] > 0)


# ---------------------------------------------------------------------------
# classes / masteries / skills
# ---------------------------------------------------------------------------

def mastery_entries(doc: dict) -> list[dict]:
    """Skill entries that are class masteries (records/skills/playerclassNN/_classtraining...)."""
    b8 = block(doc, 8)
    return [s for s in b8["skills"] if "_classtraining_" in s["skill_name"]]


def mastery_numbers(doc: dict) -> list[int]:
    nums = []
    for s in mastery_entries(doc):
        m = re.search(r"playerclass(\d+)", s["skill_name"])
        if m:
            nums.append(int(m.group(1)))
    return nums


def _update_class_tag(doc: dict, db) -> None:
    doc["header"]["player_class_tag"] = db.class_tag_for_masteries(mastery_numbers(doc))


def add_mastery(doc: dict, db, class_number: int, level: int = 1) -> None:
    cls = db.class_by_number(class_number)
    if cls is None or not cls["mastery_record"]:
        raise ValueError(f"unknown class {class_number}")
    if class_number in mastery_numbers(doc):
        set_mastery_level(doc, db, class_number, level)
        return
    if len(mastery_entries(doc)) >= 2:
        raise ValueError("character already has two masteries; remove one first")
    b8 = block(doc, 8)
    level = max(1, min(level, 50))
    b8["skills"].append(gdc.blank_skill(cls["mastery_record"], level))
    b2 = block(doc, 2)
    b2["skill_points"] = max(0, b2["skill_points"] - level)
    _update_class_tag(doc, db)


def set_mastery_level(doc: dict, db, class_number: int, level: int) -> None:
    level = max(1, min(level, 50))
    for s in mastery_entries(doc):
        if f"playerclass{class_number:02d}" in s["skill_name"] or \
           re.search(rf"playerclass{class_number}\b", s["skill_name"]):
            b2 = block(doc, 2)
            b2["skill_points"] = max(0, b2["skill_points"] - (level - s["level"]))
            s["level"] = level
            return
    raise ValueError(f"class {class_number} is not one of this character's masteries")


def remove_mastery(doc: dict, db, class_number: int, refund: bool = True) -> int:
    """Remove a mastery and all skills belonging to that class.

    Returns the number of skill points refunded.
    """
    b8 = block(doc, 8)
    prefix = f"records/skills/playerclass{class_number:02d}/"
    removed_levels = 0
    removed_names = set()
    kept = []
    for s in b8["skills"]:
        if s["skill_name"].startswith(prefix):
            removed_levels += s["level"]
            removed_names.add(s["skill_name"])
        else:
            kept.append(s)
    b8["skills"] = kept
    _scrub_skill_references(doc, removed_names)
    if refund and removed_levels:
        b2 = block(doc, 2)
        b2["skill_points"] += removed_levels
    _update_class_tag(doc, db)
    return removed_levels


def set_skill_level(doc: dict, db, skill_record: str, level: int,
                    spend_points: bool = True) -> None:
    """Set a class skill's level, adding the entry if needed (level 0 removes)."""
    b8 = block(doc, 8)
    b2 = block(doc, 2)
    for i, s in enumerate(b8["skills"]):
        if s["skill_name"] == skill_record:
            delta = level - s["level"]
            if level <= 0:
                removed = b8["skills"].pop(i)
                _scrub_skill_references(doc, {removed["skill_name"]})
                if spend_points:
                    b2["skill_points"] += s["level"]
            else:
                s["level"] = level
                if spend_points:
                    b2["skill_points"] = max(0, b2["skill_points"] - delta)
            return
    if level > 0:
        b8["skills"].append(gdc.blank_skill(skill_record, level))
        if spend_points:
            b2["skill_points"] = max(0, b2["skill_points"] - level)


def skill_level(doc: dict, skill_record: str) -> int:
    for s in block(doc, 8)["skills"]:
        if s["skill_name"] == skill_record:
            return s["level"]
    return 0


def respec_class_skills(doc: dict, db) -> int:
    """Remove all class skills (keeping masteries, defaults, devotions). Returns refund."""
    b8 = block(doc, 8)
    refund = 0
    removed = set()
    kept = []
    for s in b8["skills"]:
        name = s["skill_name"]
        is_class_skill = name.startswith("records/skills/playerclass") and \
            "_classtraining_" not in name
        if is_class_skill:
            refund += s["level"]
            removed.add(name)
        else:
            kept.append(s)
    b8["skills"] = kept
    _scrub_skill_references(doc, removed)
    block(doc, 2)["skill_points"] += refund
    return refund


def respec_devotion(doc: dict, db) -> int:
    """Remove all devotion stars and refund the points."""
    b8 = block(doc, 8)
    refund = 0
    removed = set()
    kept = []
    for s in b8["skills"]:
        if s["skill_name"].startswith(DEVOTION_PREFIX):
            refund += 1
            removed.add(s["skill_name"])
        else:
            kept.append(s)
    b8["skills"] = kept
    _scrub_skill_references(doc, removed)
    b2 = block(doc, 2)
    b2["devotion_points"] += refund
    return refund


def _scrub_skill_references(doc: dict, removed_names: set[str]) -> None:
    """Clear autocast/hotbar/skill-set references to removed skills."""
    if not removed_names:
        return
    b8 = block(doc, 8)
    for s in b8["skills"]:
        if s.get("autocast_skill_name") in removed_names:
            s["autocast_skill_name"] = ""
            s["autocast_controller_name"] = ""
    b14 = gdc.get_block(doc, 14)
    if b14 is not None:
        for slot in b14.get("hotslots", []):
            if slot.get("type") == 0 and slot.get("skill_name") in removed_names:
                slot.clear()
                slot["type"] = 0xFFFFFFFF
        for ss in b14.get("skill_sets", []):
            if ss.get("primary_skill") in removed_names:
                ss["primary_skill"] = ""
            if ss.get("secondary_skill") in removed_names:
                ss["secondary_skill"] = ""


# ---------------------------------------------------------------------------
# items
# ---------------------------------------------------------------------------

# Conservative grid footprints (cols x rows) used when auto-placing items.
_SMALL_TYPES = {
    "ArmorJewelry_Amulet", "ArmorJewelry_Ring", "ArmorJewelry_Medal",
    "ItemRelic", "ItemArtifact", "ItemEnchantment",
    "OneShot_PotionHealth", "OneShot_PotionMana", "OneShot_Food",
    "OneShot_Scroll", "OneShot_SkillUnlock", "OneShot_EndlessDungeon",
    "ItemUsableSkill", "ItemAttributeReset", "ItemDevotionReset",
    "ItemDifficultyUnlock", "ItemFactionBooster", "ItemFactionWarrant",
    "ItemTransmuter", "ItemTransmuterSet", "QuestItem", "ItemNote",
    "ItemArtifactFormula", "ItemSetFormula", "ItemRandomSetFormula",
}


def footprint_for_type(rtype: str) -> tuple[int, int]:
    if rtype in _SMALL_TYPES:
        return (1, 1)
    return (2, 4)  # safe bounding box for any weapon/armor piece


def iter_containers(doc: dict, stash_doc: dict | None = None):
    """Yield (label, kind, container) for every item container.

    kind: 'sack' (items list, int xy), 'page' (stash page, int xy),
          'tpage' (transfer stash page, float xy), 'equipment', 'weapon_set'.
    """
    b3 = gdc.get_block(doc, 3)
    if b3 and b3.get("has_data"):
        for i, sack in enumerate(b3["sacks"]):
            yield (f"Bag {i + 1}", "sack", sack)
    b4 = gdc.get_block(doc, 4)
    if b4:
        for i, page in enumerate(b4["pages"]):
            yield (f"Personal stash {i + 1}", "page", page)
    if stash_doc:
        for i, page in enumerate(stash_doc["pages"]):
            yield (f"Transfer stash {i + 1}", "tpage", page)


def container_grid_size(kind: str, container: dict, label: str = "") -> tuple[int, int]:
    if kind == "sack":
        # Main inventory (Bag 1) is 12x8; additional bags are 8x8
        # (verified from item positions in real saves).
        return (12, 8) if label.endswith(" 1") or not label else (8, 8)
    return (max(1, container.get("width", 10)), max(1, container.get("height", 18)))


def find_free_spot(kind: str, container: dict, fw: int, fh: int,
                   label: str = "") -> tuple[int, int] | None:
    """Find a free (x, y) for a fw x fh item using conservative occupancy."""
    width, height = container_grid_size(kind, container, label)
    occupied = [[False] * height for _ in range(width)]
    for item in container["items"]:
        ix, iy = int(item["x"]), int(item["y"])
        rec_w, rec_h = 2, 4  # assume the worst for existing items
        if item.get("stack_count", 1) > 1:
            rec_w, rec_h = 1, 1
        for dx in range(rec_w):
            for dy in range(rec_h):
                if 0 <= ix + dx < width and 0 <= iy + dy < height:
                    occupied[ix + dx][iy + dy] = True
    for y in range(0, height - fh + 1):
        for x in range(0, width - fw + 1):
            if all(not occupied[x + dx][y + dy]
                   for dx in range(fw) for dy in range(fh)):
                return (x, y)
    return None


def forge_item(db, record: str, prefix: str = "", suffix: str = "",
               seed: int | None = None, stack: int = 1,
               relic_name: str = "", relic_bonus: str = "",
               augment_name: str = "", transmute: str = "") -> dict:
    item = gdc.new_item(record, seed if seed is not None else new_seed())
    item["prefix_name"] = prefix
    item["suffix_name"] = suffix
    item["transmute_name"] = transmute
    item["relic_name"] = relic_name
    item["relic_bonus"] = relic_bonus
    if relic_name:
        item["relic_seed"] = new_seed()
    item["augment_name"] = augment_name
    if augment_name:
        item["augment_seed"] = new_seed()
    item["stack_count"] = max(1, stack)
    return item


def add_item(doc: dict, db, item: dict, stash_doc: dict | None = None,
             target_label: str | None = None) -> str:
    """Place a forged item into the first free spot (or a named container).

    Returns the container label used. Raises if no space anywhere.
    """
    rtype = db.record_type(item["basename"]) or ""
    fw, fh = footprint_for_type(rtype)
    containers = list(iter_containers(doc, stash_doc))
    if target_label:
        containers = [c for c in containers if c[0] == target_label] + \
                     [c for c in containers if c[0] != target_label]
    for label, kind, container in containers:
        if kind not in ("sack", "page", "tpage"):
            continue
        spot = find_free_spot(kind, container, fw, fh, label)
        if spot is None:
            continue
        placed = dict(item)
        if kind in ("page", "tpage"):  # stash pages store float coordinates
            placed["x"], placed["y"] = float(spot[0]), float(spot[1])
        else:
            placed["x"], placed["y"] = spot
        container["items"].append(placed)
        return label
    raise ValueError("no free space found in any bag or stash page")


def relic_completion_bonuses(db, artifact_record: str) -> list[tuple[str, str]]:
    """Valid completion-bonus records for a relic: [(record, display)]."""
    rec = db.record(artifact_record)
    if not rec:
        return []
    table_path = rec.get("bonusTableName")
    if not isinstance(table_path, str) or not table_path:
        return []
    table = db.record(table_path)
    if not table:
        return []
    out = []
    for k, v in table.items():
        if k.startswith("randomizerName") and isinstance(v, str) and v:
            bonus = db.record(v)
            label = v.rsplit("/", 1)[-1]
            if bonus:
                tag_name = bonus.get("lootRandomizerName")
                label = (db.tag(tag_name) if tag_name else "") or \
                    clean_file_label(bonus.get("FileDescription", "")) or label
            out.append((v, label))
    return out


def clean_file_label(s: str) -> str:
    return re.sub(r"\^.", "", s or "").strip()


# ---------------------------------------------------------------------------
# factions
# ---------------------------------------------------------------------------

REP_LEVELS = [
    ("Nemesis", -50001), ("Hated", -25001), ("Despised", -5001), ("Hostile", -1001),
    ("Neutral", 0), ("Friendly", 1000), ("Respected", 8000), ("Honored", 20000),
    ("Revered", 40000),
]


def set_faction_value(doc: dict, slot: int, value: float, unlocked: bool = True) -> None:
    b13 = block(doc, 13)
    while len(b13["factions"]) <= slot:
        b13["factions"].append({"changed": False, "unlocked": False,
                                "value": 0.0, "positive_boost": 0.0,
                                "negative_boost": 0.0})
    f = b13["factions"][slot]
    f["value"] = float(value)
    f["changed"] = True
    f["unlocked"] = unlocked


# Save-array slots of the reputation factions that are safely friendly:
# Devil's Crossing, Rovers, Homestead, The Outcast, Death's Vigil,
# Black Legion, Kymon's Chosen, Coven of Ugdenbog, Barrowholm,
# Malmouth Resistance, Cult of Bysmiel, Cult of Dreeg, Cult of Solael.
FRIENDLY_FACTION_SLOTS = [1, 6, 8, 10, 11, 13, 14, 15, 16, 17, 19, 20, 21]


def max_all_friendly_factions(doc: dict, db) -> None:
    """Set the standard friendly factions to Revered (enemy factions untouched)."""
    for slot in FRIENDLY_FACTION_SLOTS:
        set_faction_value(doc, slot, 50000.0)


# ---------------------------------------------------------------------------
# progress / difficulty
# ---------------------------------------------------------------------------

def unlock_difficulty(doc: dict, target: int) -> None:
    """0=Normal, 1=Elite, 2=Ultimate. Marks lower difficulties complete."""
    b1 = block(doc, 1)
    if target >= 1:
        b1["greatest_difficulty"] = max(b1["greatest_difficulty"], target)
    b16 = gdc.get_block(doc, 16)
    if b16 is not None and "difficulty_skip" in b16 and target >= 1:
        b16["difficulty_skip"] = 1


def get_tokens(doc: dict, difficulty: int) -> list[str]:
    b10 = block(doc, 10)
    return b10["tokens_per_difficulty"][difficulty]


def copy_progress_blocks(dst_doc: dict, src_doc: dict,
                         difficulties: list[int] | None = None) -> None:
    """Copy waypoints/markers/shrines/spawn points/tokens from another character."""
    diffs = difficulties if difficulties is not None else [0, 1, 2]
    for bid, field in ((5, "spawn_points"), (6, "teleporter_points"), (7, "markers")):
        src = gdc.get_block(src_doc, bid)
        dst = gdc.get_block(dst_doc, bid)
        if src and dst:
            for d in diffs:
                dst[field][d] = list(src[field][d])
    src17, dst17 = gdc.get_block(src_doc, 17), gdc.get_block(dst_doc, 17)
    if src17 and dst17:
        for d in diffs:
            dst17["shrines"][d] = list(src17["shrines"][d])
            dst17["shrines"][d + 3] = list(src17["shrines"][d + 3])
    src10, dst10 = gdc.get_block(src_doc, 10), gdc.get_block(dst_doc, 10)
    if src10 and dst10:
        for d in diffs:
            dst10["tokens_per_difficulty"][d] = list(src10["tokens_per_difficulty"][d])
    # current respawn: keep destination's own
    src1, dst1 = gdc.get_block(src_doc, 1), gdc.get_block(dst_doc, 1)
    if src1 and dst1:
        dst1["greatest_difficulty"] = max(dst1["greatest_difficulty"],
                                          src1["greatest_difficulty"])
        dst1["in_main_quest"] = src1["in_main_quest"]


# ---------------------------------------------------------------------------
# story skip: quest completion, tokens, waypoints
# ---------------------------------------------------------------------------

# Quests that represent player choices (or oddities) and must never be
# auto-completed — the player should make these choices in game.
CHOICE_QUEST_FILES = {
    "mq_barrowholmfriendly.qst", "mq_barrowholmhostile.qst",  # Barrowholm stance
    "mq_03_pledgingloyalty.qst",                              # FG cult pledge
    "mq_b00_bysmielarc.qst", "mq_b01_gatheringessence.qst",   # FG cult arcs
    "mq_b02_gatheringpower.qst", "mq_b03_summoningritual.qst",
    "mq_d00_dreegarc.qst", "mq_d01_cleansethecorrupted.qst",
    "mq_d02_cleansetheusurper.qst", "mq_d03_foretoldfuture.qst",
    "mq_s00_solaelarc.qst", "mq_s01_asourceofpower.qst",
    "mq_s02_noroomforweakness.qst", "mq_s03_heartastribute.qst",
    "mq_.qst",
}

# Task states observed in real saves:
#   state 1 / in_progress 0 : quest registered/available, not accepted
#   state 2 / in_progress 0 : auto-closed breadcrumb
#   state 3 / in_progress 1 : accepted (and, when all tasks show this, done)
TASK_STATE_DONE = 3

SKIP_PRESETS = {
    "aom": {
        "label": "Ashes of Malmouth start (finish base campaign)",
        "sources": ("base",),
        "level": 50,
        "waypoints": ("base", "aom"),
    },
    "foa": {
        "label": "Fangs of Asterkarn start (finish base + AoM)",
        "sources": ("base", "gdx1"),
        "level": 65,
        "waypoints": ("base", "aom", "foa"),
    },
    "fg": {
        "label": "Forgotten Gods start (accessible from level 1; waypoints + level only)",
        "sources": (),
        "level": 15,
        "waypoints": ("base", "fg"),
    },
}


def skip_quest_defs(db, sources: tuple[str, ...]) -> list[dict]:
    return [q for q in db.main_quests(sources)
            if q["file"] not in CHOICE_QUEST_FILES]


def tokens_for_quest_defs(defs: list[dict]) -> list[str]:
    """Net story tokens after completing these quests (grants minus removals)."""
    removed = set()
    for d in defs:
        removed.update(d["remove_tokens"])
    out, seen = [], set()
    for d in defs:
        for tok in d["give_tokens"]:
            if tok not in removed and tok not in seen:
                seen.add(tok)
                out.append(tok)
    return out


def add_tokens(char_doc: dict, quest_doc: dict | None, difficulty: int,
               tokens: list[str]) -> int:
    """Add tokens to both stores (gdc block 10 and the quests.gdd file)."""
    added = 0
    gdc_tokens = get_tokens(char_doc, difficulty)
    gdd_tokens = None
    if quest_doc is not None:
        from . import gdd as gdd_mod
        gdd_tokens = gdd_mod.get_tokens(quest_doc)
    for tok in tokens:
        if tok not in gdc_tokens:
            gdc_tokens.append(tok)
            added += 1
        if gdd_tokens is not None and tok not in gdd_tokens:
            gdd_tokens.append(tok)
    return added


def complete_quest_entry(quest_doc: dict, quest_def: dict) -> bool:
    """Mark an already-registered quest as completed in the quest log.

    Only touches existing entries (world gating is done by tokens); returns
    True if an entry was updated.
    """
    for block in quest_doc["blocks"]:
        if block["id"] != 11:
            continue
        for quest in block["quests"]:
            if quest["id1"] == quest_def["uid"]:
                for task in quest["tasks"]:
                    task["state"] = TASK_STATE_DONE
                    task["in_progress"] = 1
                return True
    return False


def unlock_waypoints(char_doc: dict, db, difficulties: list[int],
                     campaigns: set[str] | None = None) -> int:
    """Add riftgate UIDs to the character's teleporter lists.

    `campaigns` filters by expansion ("base", "aom", "fg", "foa");
    None means all. Returns how many were newly added.
    """
    b6 = block(char_doc, 6)
    added = 0
    for d in difficulties:
        have = {bytes(u) for u in b6["teleporter_points"][d]}
        for gate in db.riftgates:
            if campaigns is not None and gate["campaign"] not in campaigns:
                continue
            if gate["uid"] not in have:
                b6["teleporter_points"][d].append(gate["uid"])
                have.add(gate["uid"])
                added += 1
    return added


def apply_skip(db, char_doc: dict, quest_docs: dict[int, dict | None],
               preset_key: str, difficulties: list[int],
               set_level_to: int | None = None,
               waypoint_campaigns: set[str] | None = None,
               revere_factions: bool = False) -> list[str]:
    """Apply a story-skip preset. Returns human-readable summary lines.

    `waypoint_campaigns`: which campaigns' waypoints to unlock (empty/None
    for none; defaults come from the preset in the UI/CLI layers).
    """
    preset = SKIP_PRESETS[preset_key]
    lines = []

    defs = skip_quest_defs(db, preset["sources"])
    if defs:
        tokens = tokens_for_quest_defs(defs)
        for d in difficulties:
            n_tok = add_tokens(char_doc, quest_docs.get(d), d, tokens)
            n_done = 0
            if quest_docs.get(d) is not None:
                for qd in defs:
                    if complete_quest_entry(quest_docs[d], qd):
                        n_done += 1
            lines.append(f"{DIFFICULTIES[d]}: added {n_tok} story tokens, "
                         f"marked {n_done} registered quests completed "
                         f"({len(defs)} quest chains applied)")

    if waypoint_campaigns:
        n = unlock_waypoints(char_doc, db, difficulties, set(waypoint_campaigns))
        lines.append(f"Unlocked {n} waypoints ({', '.join(sorted(waypoint_campaigns))}) "
                     f"across {', '.join(DIFFICULTIES[d] for d in difficulties)}")

    if set_level_to:
        set_level(char_doc, db, set_level_to)
        lines.append(f"Level set to {set_level_to} (XP and points adjusted)")

    if revere_factions:
        max_all_friendly_factions(char_doc, db)
        lines.append("Friendly factions set to Revered")

    return lines


# ---------------------------------------------------------------------------
# blueprints
# ---------------------------------------------------------------------------

def learn_all_blueprints(formulas_doc: dict, db) -> int:
    from . import gsf
    known = gsf.known_records(formulas_doc)
    added = 0
    for bp in db.blueprints:
        if bp["record"] not in known:
            formulas_doc["entries"].append({"item_name": bp["record"], "formula_read": 1})
            added += 1
    return added
