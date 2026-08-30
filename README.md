# Grim Dawn Save Editor

A full-featured save editor for Grim Dawn, supporting the base game through
**Fangs of Asterkarn** (the FoA save-format changes were reverse-engineered for
this tool and verified byte-for-byte against real saves).

## Features

- **Character**: name (renames the save folder too), sex, hardcore flag, level
  (auto-adjusts XP and grants the matching attribute/skill points), money,
  Crucible tributes, attributes, unspent point pools, devotion points,
  **difficulty unlock** (Elite/Ultimate without playing through).
- **Classes & skills**: add/remove/change your two masteries (all 10 classes
  incl. Berserker), set mastery bar levels, set any class skill's level,
  full skill respec and devotion respec with point refunds. The character-sheet
  class name/tag updates correctly (e.g. Arcanist+Necromancer → Spellbinder).
- **Inventory & stashes**: view/edit every bag, the personal stash, equipped
  gear and the shared transfer stash — duplicate items, delete, change stack
  sizes, reroll item stats (seed).
- **Item forge**: search all ~10,000 items in the game database by name with
  quality/category filters and forge any of them — with any prefix/suffix
  affix, chosen relic completion bonus, stack count and seed — directly into a
  bag or stash.
- **Factions**: set any reputation (one click to Revered/Nemesis), or revere
  every friendly faction at once.
- **Story skip**: one-click presets ("Forgotten Gods start", "Ashes of
  Malmouth start", "Fangs of Asterkarn start") that complete the relevant
  main-quest chains (quest log + story tokens, leaving player-choice quests
  like the cult pledge untouched), unlock **all 72 waypoints** across every
  campaign, and set an appropriate level — so you can rift straight to the
  content you want. Also: a full **quest log viewer** with real quest/task
  names and states (per difficulty) and per-quest "mark completed", copying
  progress wholesale from another character, and a raw token editor.
- **Blueprints**: learn every crafting blueprint in the game with one click.
- **Safety**: a zip backup of the entire save folder is created automatically
  before every write (kept: last 20), with one-click restore. The save parser
  is validated by a round-trip test suite that requires byte-identical output
  on unmodified files.

## Requirements

- Python 3.10+ with `PySide6` and `lz4`:
  `python -m pip install --user PySide6 lz4`
- A Grim Dawn installation (the editor reads `database.arz` for item/skill/
  class data; it auto-detects the install when placed in the game folder).

## Run

Double-click **`GD Save Editor.bat`** (or `python gui\app.py`).

- Saves are auto-detected in both locations Grim Dawn uses:
  - Steam cloud: `Steam\userdata\<id>\219990\remote\save`
  - Local: `Documents\My Games\Grim Dawn\save`
- **Close Grim Dawn (or sit at the main menu) before saving changes.** The
  game only reads saves on character load, and writes its own on save/exit —
  editing while a character is in play will be overwritten.
- If you use Steam cloud saves, Steam may show a "sync conflict" after
  editing; choose **Upload to the Steam Cloud**.

## Building the Windows executable (what's uploaded to Nexus)

The release is a plain [PyInstaller](https://pyinstaller.org) one-folder
bundle of this repository — no other code is included. To reproduce it:

```bat
:: Windows, Python 3.11+ (release built with Python 3.13.6)
python -m pip install PySide6 lz4 pyinstaller
git clone https://github.com/kraken444444/grim-dawn-save-editor
cd grim-dawn-save-editor
python tools\make_icon.py
python -m PyInstaller --noconfirm --clean --windowed --name "GD Save Editor" --icon icon.ico --paths . gui\app.py
```

The finished app is `dist\GD Save Editor\` (run `GD Save Editor.exe`).
Sanity-check a build headlessly with:

```bat
set QT_QPA_PLATFORM=offscreen
"dist\GD Save Editor\GD Save Editor.exe" --selftest
```

which exits 0 and writes `%APPDATA%\GDSaveEditor\selftest.log` when the
bundle can load the game database. You can also run from source with no
build at all: `python gui\app.py`.

## Command line

`python cli.py --help` offers scripted access: list characters, dump a save to
JSON, set level/money, forge items, learn blueprints, verify round-trips.

## Layout

```
gdsave/        save + database file formats (codec, gdc, gdd, gst, gsf, arz, arc)
gdsave/ops.py  high-level edit operations
gui/           PySide6 application
tools/         round-trip verification harness
cache/         game-database index cache (safe to delete)
```

## Credits & license

MIT licensed (see `LICENSE`). The pre-1.3 save-format knowledge builds on
[Odie's gd-edit](https://github.com/odie/gd-edit) and years of Grim Dawn
community reverse engineering (GD Stash, GD Defiler, the original forum
format threads) — no code was reused, but the groundwork mattered. The
Fangs of Asterkarn format changes, quest/token database and waypoint
extraction were reverse-engineered for this tool. Grim Dawn is the
property of Crate Entertainment; this tool reads your installed game's
database at runtime and includes no game assets.

## Format notes (Fangs of Asterkarn)

Reverse-engineered and byte-verified against real 1.3-era saves:

- Items gained 4 new u32 fields; the stack count moved to tail slot 5.
- Stash pages gained 5 trailing u32 fields.
- Skill entries gained 1 byte after the `enabled` flag.
- Block 14 hotbars are `bank_count × slots_per_bank` self-describing slots
  (2 banks for shapeshift classes), then the camera float.
- Block 16 (statistics) gained 2 trailing u32 fields (version 12).
- Quest tasks gained 1 byte after `in_progress` (since patch 1.2, block v4).
- `formulas.gst` is an unencrypted tagged stream: `itemName`/`formulaRead`
  pairs between `begin_block`/`end_block` markers.
- Personal-stash and transfer-stash item coordinates are floats; inventory
  bag coordinates are ints.
```
