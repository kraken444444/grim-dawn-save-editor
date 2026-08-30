"""Merged, indexed view of the Grim Dawn game database.

Loads database.arz plus every installed expansion database (GDX1/2/3) and the
matching Text_EN.arc localization, then builds slim indices used by the editor:
items, affixes, classes/skills, devotions, blueprints, factions, level curve.

The indices are cached to disk (pickle) keyed on the database file signatures,
so everything after the first run is instant. Full records can always be read
on demand via `record()` (cheap: per-record LZ4 decompression).
"""

from __future__ import annotations

import pickle
import re
from pathlib import Path

import struct

from . import equations, qst
from .arc import ArcFile, load_localization
from .arz import ArzFile

CACHE_VERSION = 7

# Riftgate map-group letter -> campaign (derived from the gate names:
# a/b/f/g are base Acts 1-4, h/i are AoM Acts 5-6, j is FG, k is FoA).
GATE_GROUP_CAMPAIGN = {
    "a": "base", "b": "base", "f": "base", "g": "base",
    "h": "aom", "i": "aom",
    "j": "fg",
    "k": "foa",
}

CAMPAIGN_LABELS = {
    "base": "Base campaign (Acts 1-4)",
    "aom": "Ashes of Malmouth",
    "fg": "Forgotten Gods",
    "foa": "Fangs of Asterkarn",
    "other": "Other",
}

# Item record classes offered by the item forge, grouped for the UI.
ITEM_CATEGORIES = {
    "Weapons": [
        "WeaponMelee_Sword", "WeaponMelee_Axe", "WeaponMelee_Mace",
        "WeaponMelee_Dagger", "WeaponMelee_Scepter",
        "WeaponMelee_Sword2h", "WeaponMelee_Axe2h", "WeaponMelee_Mace2h",
        "WeaponMelee_Spear2h",
        "WeaponHunting_Ranged1h", "WeaponHunting_Ranged2h",
        "WeaponMagical_Staff",
    ],
    "Shields & Offhands": ["WeaponArmor_Shield", "WeaponArmor_Offhand"],
    "Armor": [
        "ArmorProtective_Head", "ArmorProtective_Shoulders", "ArmorProtective_Chest",
        "ArmorProtective_Hands", "ArmorProtective_Waist", "ArmorProtective_Legs",
        "ArmorProtective_Feet",
    ],
    "Jewelry": ["ArmorJewelry_Amulet", "ArmorJewelry_Ring", "ArmorJewelry_Medal"],
    "Components": ["ItemRelic"],
    "Relics": ["ItemArtifact"],
    "Augments": ["ItemEnchantment"],
    "Consumables & Misc": [
        "OneShot_PotionHealth", "OneShot_PotionMana", "OneShot_Food",
        "OneShot_Scroll", "OneShot_SkillUnlock", "OneShot_EndlessDungeon",
        "ItemUsableSkill", "ItemAttributeReset", "ItemDevotionReset",
        "ItemDifficultyUnlock", "ItemFactionBooster", "ItemFactionWarrant",
        "ItemTransmuter", "ItemTransmuterSet", "QuestItem", "ItemNote",
    ],
    "Blueprints (as items)": [
        "ItemArtifactFormula", "ItemSetFormula", "ItemRandomSetFormula",
    ],
}

ALL_ITEM_TYPES = {t for types in ITEM_CATEGORIES.values() for t in types}
TYPE_TO_CATEGORY = {t: cat for cat, types in ITEM_CATEGORIES.items() for t in types}

BLUEPRINT_TYPES = {"ItemArtifactFormula", "ItemSetFormula", "ItemRandomSetFormula"}

# Save-file faction array indices, in gamefactions.tpl variable order
# (verified empirically against real characters' reputation values).
FACTION_SLOT_KEYS = [
    "factionPlayer", "factionSurvivors", "factionAetherials", "factionCthonians",
    "factionOutlaws", "factionBeasts", "factionDrifters", "factionNeutralNPC",
] + [f"factionUser{i}" for i in range(2, 41)]

# Fallback display names when no localization tag exists for a faction.
FACTION_FALLBACK_NAMES = {
    "factionPlayer": "Player",
    "factionSurvivors": "Devil's Crossing",
    "factionAetherials": "Aetherials",
    "factionCthonians": "Chthonians",
    "factionOutlaws": "Cronley's Gang",
    "factionBeasts": "Beasts",
    "factionDrifters": "Rovers",
    "factionNeutralNPC": "Neutral NPCs",
}


def clean_text(s: str | None) -> str:
    """Strip ^x color codes and similar markup from display strings."""
    if not s:
        return ""
    return re.sub(r"\^.", "", s).replace("{^E}", "").strip()


class GameDB:
    def __init__(self, game_dir: str | Path, cache_dir: str | Path | None = None,
                 progress=None):
        self.game_dir = Path(game_dir)
        self.progress = progress or (lambda msg: None)

        db_paths = [self.game_dir / "database" / "database.arz"]
        loc_paths = [self.game_dir / "resources" / "Text_EN.arc"]
        for i in (1, 2, 3, 4):
            p = self.game_dir / f"gdx{i}" / "database" / f"GDX{i}.arz"
            if p.exists():
                db_paths.append(p)
                lp = self.game_dir / f"gdx{i}" / "resources" / "Text_EN.arc"
                if lp.exists():
                    loc_paths.append(lp)
        if not db_paths[0].exists():
            raise FileNotFoundError(f"database.arz not found under {self.game_dir}")

        self.progress("Loading game databases...")
        self.dbs = [ArzFile(p) for p in db_paths]

        self.progress("Loading localization...")
        self.loc: dict[str, str] = {}
        for p in loc_paths:
            self.loc.update(load_localization(p))

        if cache_dir:
            self.cache_dir = Path(cache_dir)
        else:
            import sys
            if getattr(sys, "frozen", False):
                from .locations import app_data_dir
                self.cache_dir = app_data_dir() / "cache"
            else:
                self.cache_dir = Path(__file__).resolve().parent.parent / "cache"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._index = self._load_or_build_index(db_paths)

    # -- raw access ---------------------------------------------------------

    def record(self, name: str) -> dict | None:
        """Read a full record, later expansions taking priority."""
        for db in reversed(self.dbs):
            rec = db.read_record(name)
            if rec is not None:
                return rec
        return None

    def record_type(self, name: str) -> str | None:
        for db in reversed(self.dbs):
            t = db.record_type(name)
            if t is not None:
                return t
        return None

    def tag(self, tag_name: str | None) -> str:
        if not tag_name:
            return ""
        return clean_text(self.loc.get(tag_name, ""))

    def display_name(self, rec: dict) -> str:
        for field in ("itemNameTag", "description"):
            t = rec.get(field)
            if isinstance(t, str) and t:
                name = self.tag(t)
                if name:
                    return name
        fd = rec.get("FileDescription")
        if isinstance(fd, str) and fd:
            return clean_text(fd)
        return rec["_recordname"].rsplit("/", 1)[-1].replace(".dbr", "")

    # -- index --------------------------------------------------------------

    def _signature(self, db_paths):
        return [(str(p), p.stat().st_size, int(p.stat().st_mtime)) for p in db_paths]

    def _load_or_build_index(self, db_paths) -> dict:
        sig = self._signature(db_paths)
        cache_file = self.cache_dir / "gamedb_index.pkl"
        if cache_file.exists():
            try:
                with open(cache_file, "rb") as f:
                    cached = pickle.load(f)
                if cached.get("version") == CACHE_VERSION and cached.get("sig") == sig:
                    return cached
            except Exception:
                pass
        index = self._build_index()
        index["version"] = CACHE_VERSION
        index["sig"] = sig
        try:
            with open(cache_file, "wb") as f:
                pickle.dump(index, f)
        except Exception:
            pass
        return index

    def _iter_records_of_types(self, wanted: set[str]):
        """Yield (name, type, record) for wanted types, later dbs overriding."""
        seen: dict[str, int] = {}  # name -> db index that wins
        for i, db in enumerate(self.dbs):
            for name, info in db.records.items():
                if info.rtype in wanted:
                    seen[name] = i
        for name, i in seen.items():
            rec = self.dbs[i].read_record(name)
            yield name, rec["_type"], rec

    def _build_index(self) -> dict:
        index: dict = {}

        # --- items ---
        self.progress("Indexing items...")
        items = []
        for name, rtype, rec in self._iter_records_of_types(ALL_ITEM_TYPES):
            display = self.display_name(rec)
            items.append({
                "record": name,
                "type": rtype,
                "category": TYPE_TO_CATEGORY[rtype],
                "name": display,
                "classification": rec.get("itemClassification", "") or "",
                "item_level": int(rec.get("itemLevel", 0) or 0),
                "level_req": int(rec.get("levelRequirement", 0) or 0),
                "max_stack": int(rec.get("maxStackSize", 1) or 1),
            })
        items.sort(key=lambda x: (x["category"], x["name"].lower()))
        index["items"] = items

        # --- affixes ---
        self.progress("Indexing affixes...")
        affixes = []
        for name, rtype, rec in self._iter_records_of_types({"LootRandomizer"}):
            tag_name = rec.get("lootRandomizerName")
            display = self.tag(tag_name) if tag_name else ""
            if not display:
                display = clean_text(rec.get("FileDescription", "")) or name.rsplit("/", 1)[-1]
            kind = "prefix" if "/prefix/" in name else ("suffix" if "/suffix/" in name else "other")
            affixes.append({
                "record": name,
                "name": display,
                "kind": kind,
                "classification": rec.get("itemClassification", "") or "",
                "level_req": int(rec.get("levelRequirement", 0) or 0),
            })
        affixes.sort(key=lambda x: x["name"].lower())
        index["affixes"] = affixes

        # --- classes & their skills ---
        self.progress("Indexing classes and skills...")
        classes = []
        master = self.record("records/ui/skills/skills_mastertable.dbr") or {}
        panes = sorted(
            ((int(k.replace("skillCtrlPane", "")), v) for k, v in master.items()
             if k.startswith("skillCtrlPane") and isinstance(v, str)),
            key=lambda kv: kv[0])
        for pane_no, table_path in panes:
            ct = self.record(table_path)
            if not ct:
                continue
            title = self.tag(ct.get("skillTabTitle")) or f"Class {pane_no}"
            buttons = ct.get("tabSkillButtons", [])
            if isinstance(buttons, str):
                buttons = [buttons]
            mastery = None
            skills = []
            for btn_path in buttons:
                btn = self.record(btn_path)
                if not btn:
                    continue
                skill_path = btn.get("skillName")
                if not isinstance(skill_path, str) or not skill_path:
                    continue
                srec = self.record(skill_path)
                if not srec:
                    continue
                if srec.get("Class") == "Skill_Mastery":
                    mastery = skill_path
                    continue
                sname = self.tag(srec.get("skillDisplayName")) or \
                    skill_path.rsplit("/", 1)[-1].replace(".dbr", "")
                buddy = srec.get("buddySkillName", "")
                skills.append({
                    "record": skill_path,
                    "name": sname,
                    "max_level": int(srec.get("skillMaxLevel", 16) or 16),
                    "ultimate_level": int(srec.get("skillUltimateLevel", 0) or 0),
                    "tier": int(srec.get("skillTier", 0) or 0),
                    "is_modifier": srec.get("Class") in ("Skill_Modifier", "Skill_Transmuter"),
                })
            # class number from the mastery record path (playerclassNN)
            m = re.search(r"playerclass(\d+)", mastery or "")
            class_num = int(m.group(1)) if m else pane_no
            classes.append({
                "number": class_num,
                "name": title,
                "mastery_record": mastery,
                "skills": skills,
            })
        index["classes"] = classes

        # --- devotions ---
        self.progress("Indexing devotions...")
        devotions = []
        seen_dev: set[str] = set()
        for db in self.dbs:
            for name, info in db.records.items():
                if name.startswith("records/skills/devotion/") and name not in seen_dev:
                    seen_dev.add(name)
        for name in sorted(seen_dev):
            rec = self.record(name)
            if not rec or not rec.get("Class", "").startswith("Skill"):
                continue
            dname = self.tag(rec.get("skillDisplayName")) or name.rsplit("/", 1)[-1]
            devotions.append({"record": name, "name": dname})
        index["devotions"] = devotions

        # --- blueprints ---
        self.progress("Indexing blueprints...")
        blueprints = []
        for name, rtype, rec in self._iter_records_of_types(BLUEPRINT_TYPES):
            if "/blueprints/" not in name:
                continue
            target = rec.get("artifactName")
            display = ""
            if isinstance(target, str) and target:
                trec = self.record(target)
                if trec:
                    display = self.display_name(trec)
            if not display:
                display = self.display_name(rec)
            blueprints.append({"record": name, "name": display, "type": rtype})
        blueprints.sort(key=lambda x: x["name"].lower())
        index["blueprints"] = blueprints

        # --- factions ---
        self.progress("Indexing factions...")
        gf = self.record("records/game/gamefactions.dbr") or {}
        factions = []
        for slot, key in enumerate(FACTION_SLOT_KEYS):
            ctrl_path = gf.get(key)
            if not isinstance(ctrl_path, str) or not ctrl_path:
                continue
            name = ""
            ctrl = self.record(ctrl_path)
            if ctrl:
                name = self.tag(ctrl.get("description"))
            if not name:
                # try the well-known tag naming scheme
                tag_try = "tagFaction" + key.replace("faction", "")
                name = self.tag(tag_try)
            if not name:
                name = FACTION_FALLBACK_NAMES.get(key, "")
            if not name:
                base = ctrl_path.rsplit("/", 1)[-1].replace(".dbr", "")
                base = re.sub(r"^faction(gdx\d*_)?", "", base)
                name = base.replace("_", " ").title()
            factions.append({"slot": slot, "key": key, "controller": ctrl_path,
                             "name": name})
        index["factions"] = factions

        # --- quest definitions ---
        self.progress("Indexing quest definitions...")
        quests = {}
        for i, sub in enumerate(("", "gdx1", "gdx2", "gdx3", "gdx4")):
            p = (self.game_dir / sub / "resources" / "Quests.arc" if sub
                 else self.game_dir / "resources" / "Quests.arc")
            if not p.exists():
                continue
            arc = ArcFile(p)
            for name in arc.names():
                if not name.endswith(".qst"):
                    continue
                try:
                    q = qst.parse_qst(arc.read_file(name))
                except Exception:
                    continue  # a few FoA bounties use unknown condition types
                give, remove, seen = [], [], set()
                tasks = []
                for t in q["tasks"]:
                    tasks.append({"uid": t["uid"], "text": t.get("text", ""),
                                  "description": t.get("description", "")})
                    for tok in t.get("give_tokens", []):
                        if tok not in seen:
                            seen.add(tok)
                            give.append(tok)
                    for tok in t.get("remove_tokens", []):
                        remove.append(tok)
                base = name.rsplit("/", 1)[-1]
                quests[q["uid"]] = {
                    "uid": q["uid"],
                    "record": name,
                    "file": base,
                    "source": sub or "base",
                    "name": q["name"] or base,
                    "kind": ("main" if base.startswith("mq_")
                             else "side" if base.startswith("sq_")
                             else "bounty" if base.startswith("bq_")
                             else "other"),
                    "tasks": tasks,
                    "give_tokens": give,
                    "remove_tokens": remove,
                }
        index["quests"] = quests

        # --- riftgates (waypoints) from the newest world map ---
        self.progress("Extracting riftgates from the world map...")
        index["riftgates"] = self._extract_riftgates()

        # --- level curve ---
        self.progress("Indexing level curve...")
        pl = self.record("records/creatures/pc/playerlevels.dbr") or {}
        skill_pts = pl.get("skillModifierPoints", [])
        if not isinstance(skill_pts, list):
            skill_pts = [skill_pts]
        index["playerlevels"] = {
            "max_level": int(pl.get("maxPlayerLevel", 100) or 100),
            "max_devotion": int(pl.get("maxDevotionPoints", 55) or 55),
            "attr_points_per_level": int(pl.get("characterModifierPoints", 1) or 1),
            "skill_points_per_level": [int(x) for x in skill_pts],
            "xp_equation": pl.get("experienceLevelEquation", ""),
            "life_increment": float(pl.get("strengthIncrement", 0) or 0),
        }
        return index

    def _extract_riftgates(self) -> list[dict]:
        """Extract the riftgate UID table from the newest world001.map.

        The table sits near the start of the map record; parts are streamed
        with an early exit, so this is fast despite the multi-GB map.
        """
        import lz4.block
        arc_path = None
        for sub in ("gdx4", "gdx3", "gdx2", "gdx1", ""):
            p = (self.game_dir / sub / "resources" / "Levels.arc" if sub
                 else self.game_dir / "resources" / "Levels.arc")
            if p.exists():
                arc_path = p
                break
        if arc_path is None:
            return []
        try:
            arc = ArcFile(arc_path)
            name = next((n for n in arc.names() if n.endswith("world001.map")), None)
            if name is None:
                return []
            entry_type, offset, csize, dsize, parts, first_part = arc.entries[name]
            pattern = bytes([0, 0, 0, 0, 3, 0, 0, 0, 0x11, 0, 0, 0]) + b"- World Riftgates"

            buf = bytearray()
            match_off = -1
            for i in range(parts):
                ppos = arc.rt_offset + (first_part + i) * 12
                p_off, p_csize, p_dsize = struct.unpack_from("<III", arc.data, ppos)
                chunk = arc.data[p_off:p_off + p_csize]
                if p_csize != p_dsize:
                    chunk = lz4.block.decompress(chunk, uncompressed_size=p_dsize)
                buf += chunk
                if match_off < 0:
                    match_off = buf.find(pattern)
                if match_off >= 0 and len(buf) - match_off > 4_000_000:
                    break
                if match_off < 0 and len(buf) > 64_000_000:
                    return []  # not near the start; give up rather than scan GBs
            if match_off < 0:
                return []

            p = match_off + 8
            n1 = struct.unpack_from("<I", buf, p)[0]; p += 4 + n1
            n2 = struct.unpack_from("<I", buf, p)[0]; p += 4 + n2
            count = struct.unpack_from("<I", buf, p)[0]; p += 4
            gates = []
            for _ in range(min(count, 500)):
                uid = bytes(buf[p:p + 16]); p += 16
                nlen = struct.unpack_from("<I", buf, p)[0]; p += 4
                rec = buf[p:p + nlen].decode("latin-1"); p += nlen
                p += 28
                base = rec.rsplit("/", 1)[-1].replace(".dbr", "")
                m = re.match(r"riftgate([a-z])_(.+)", base)
                group = m.group(1) if m else "?"
                display = ""
                grec = self.record(rec)
                if grec:
                    display = self.tag(grec.get("description")) or \
                        self.tag(grec.get("locationTag"))
                if not display:
                    display = (m.group(2).replace("_", " ").title() if m else base)
                gates.append({"uid": uid, "record": rec, "name": display,
                              "group": group,
                              "campaign": GATE_GROUP_CAMPAIGN.get(group, "other")})
            return gates
        except Exception:
            return []

    # -- index accessors ----------------------------------------------------

    @property
    def items(self):
        return self._index["items"]

    @property
    def affixes(self):
        return self._index["affixes"]

    @property
    def classes(self):
        return self._index["classes"]

    @property
    def devotions(self):
        return self._index["devotions"]

    @property
    def blueprints(self):
        return self._index["blueprints"]

    @property
    def factions(self):
        return self._index["factions"]

    @property
    def playerlevels(self):
        return self._index["playerlevels"]

    @property
    def quests(self) -> dict:
        """Quest definitions keyed by uid (matches quests.gdd id1)."""
        return self._index["quests"]

    @property
    def riftgates(self) -> list[dict]:
        return self._index["riftgates"]

    def main_quests(self, sources: tuple[str, ...]) -> list[dict]:
        return [q for q in self.quests.values()
                if q["kind"] == "main" and q["source"] in sources]

    def class_by_mastery(self, mastery_record: str) -> dict | None:
        for c in self.classes:
            if c["mastery_record"] == mastery_record:
                return c
        return None

    def class_by_number(self, num: int) -> dict | None:
        for c in self.classes:
            if c["number"] == num:
                return c
        return None

    def class_tag_for_masteries(self, class_numbers: list[int]) -> str:
        """Header player-class tag: '' for none, tagSkillClassNameNN for one,
        tagSkillClassName{min}{max} for two (verified against real saves)."""
        nums = sorted(set(class_numbers))
        if not nums:
            return ""
        if len(nums) == 1:
            return f"tagSkillClassName{nums[0]:02d}"
        return f"tagSkillClassName{nums[0]:02d}{nums[1]:02d}"

    def class_display_for_tag(self, tag: str) -> str:
        return self.tag(tag) or (tag or "No class")

    # -- leveling math ------------------------------------------------------

    def xp_for_level(self, level: int) -> int:
        pl = self.playerlevels
        if level <= 1:
            return 0
        return int(equations.evaluate(pl["xp_equation"], {"playerLevel": level - 1}))

    def total_attribute_points(self, level: int) -> int:
        return (level - 1) * self.playerlevels["attr_points_per_level"]

    def total_skill_points(self, level: int) -> int:
        pts = self.playerlevels["skill_points_per_level"]
        total = 0
        for lv in range(level - 1):
            total += pts[lv] if lv < len(pts) else (pts[-1] if pts else 3)
        return total
