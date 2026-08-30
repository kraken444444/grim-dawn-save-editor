"""Grim Dawn Save Editor — command-line interface.

Examples:
    python cli.py list
    python cli.py info _MyChar
    python cli.py dump _MyChar > char.json
    python cli.py set-level _MyChar 100
    python cli.py set-money _MyChar 50000000
    python cli.py unlock-difficulty _MyChar ultimate
    python cli.py forge _MyChar records/items/gearweapons/swords1h/d011_sword.dbr
    python cli.py search "reaver"
    python cli.py learn-all-blueprints
    python cli.py backup
    python cli.py verify
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from gdsave import backup, gdc, gsf, locations, ops
from gdsave.gamedb import GameDB


def get_root(args) -> Path:
    if args.save_root:
        return Path(args.save_root)
    roots = locations.find_save_roots()
    if not roots:
        sys.exit("No Grim Dawn save location found (use --save-root).")
    return roots[0]["path"]


def get_db() -> GameDB:
    game_dir = locations.find_game_dir()
    if game_dir is None:
        sys.exit("Grim Dawn installation not found.")
    return GameDB(game_dir)


def json_default(o):
    if isinstance(o, bytes):
        return o.hex()
    raise TypeError


def char_path(root: Path, name: str) -> Path:
    p = root / "main" / name / "player.gdc"
    if not p.exists():
        sys.exit(f"No character folder {name!r} under {root / 'main'} "
                 f"(try 'list' for names)")
    return p


def cmd_list(args):
    root = get_root(args)
    print(f"Save root: {root}")
    for ch in locations.list_characters(root):
        hc = " [HC]" if ch["hardcore"] else ""
        print(f"  {ch['dir'].name:<28} {ch['name']:<20} level {ch['level']}{hc}")


def cmd_info(args):
    root = get_root(args)
    doc = gdc.load_character(char_path(root, args.character))
    db = get_db()
    h = doc["header"]
    b1, b2 = ops.block(doc, 1), ops.block(doc, 2)
    print(f"Name:       {h['character_name']}")
    print(f"Class:      {db.class_display_for_tag(h['player_class_tag'])}")
    print(f"Level:      {h['character_level']}  (XP {b2['experience']:,})")
    print(f"Hardcore:   {h['hardcore']}")
    print(f"Iron:       {b1['iron']:,}")
    print(f"Difficulty: {ops.DIFFICULTIES[min(b1['greatest_difficulty'], 2)]} unlocked")
    print(f"Points:     {b2['attribute_points']} attr, {b2['skill_points']} skill, "
          f"{b2['devotion_points']} devotion unspent "
          f"({ops.count_devotion_spent(doc)} devotion spent)")
    n_items = sum(len(c["items"]) for _, k, c in ops.iter_containers(doc)
                  if k in ("sack", "page"))
    print(f"Items:      {n_items} in bags/stash")


def cmd_dump(args):
    root = get_root(args)
    doc = gdc.load_character(char_path(root, args.character))
    print(json.dumps(doc, indent=2, default=json_default))


def _edit_char(args, fn):
    root = get_root(args)
    path = char_path(root, args.character)
    doc = gdc.load_character(path)
    fn(doc)
    backup.make_backup(root, note="cli")
    path.write_bytes(gdc.write_character(doc))
    print(f"Wrote {path} (backup made first)")


def cmd_set_level(args):
    db = get_db()
    _edit_char(args, lambda doc: ops.set_level(doc, db, args.level))


def cmd_set_money(args):
    _edit_char(args, lambda doc: ops.block(doc, 1).__setitem__("iron", args.amount))


def cmd_unlock_difficulty(args):
    target = {"normal": 0, "elite": 1, "ultimate": 2}[args.difficulty.lower()]
    _edit_char(args, lambda doc: ops.unlock_difficulty(doc, target))


def cmd_forge(args):
    db = get_db()

    def forge(doc):
        item = ops.forge_item(db, args.record, prefix=args.prefix or "",
                              suffix=args.suffix or "", stack=args.stack)
        where = ops.add_item(doc, db, item)
        print(f"Forged {args.record} into {where}")

    _edit_char(args, forge)


def cmd_search(args):
    db = get_db()
    text = args.text.lower()
    count = 0
    for it in db.items:
        if text in it["name"].lower() or text in it["record"]:
            print(f"  {it['name']:<44} {it['classification'] or '-':<10} "
                  f"lv{it['level_req'] or 0:<4} {it['record']}")
            count += 1
            if count >= args.limit:
                print("  ... (more)")
                break


def cmd_learn_all(args):
    root = get_root(args)
    db = get_db()
    p = root / "formulas.gst"
    if not p.exists():
        sys.exit("formulas.gst not found")
    fdoc = gsf.load_formulas(p)
    added = ops.learn_all_blueprints(fdoc, db)
    backup.make_backup(root, note="cli")
    p.write_bytes(gsf.write_formulas(fdoc))
    print(f"Learned {added} new blueprints ({len(fdoc['entries'])} total)")


def cmd_skip(args):
    root = get_root(args)
    db = get_db()
    path = char_path(root, args.character)
    doc = gdc.load_character(path)
    from gdsave import gdd
    diffs = [args.difficulty] if args.difficulty is not None else [0]
    quest_docs = {}
    for d in diffs:
        qp = root / "main" / args.character / "levels_world001.map" / \
            ["Normal", "Elite", "Ultimate"][d] / "quests.gdd"
        quest_docs[d] = gdd.load_quests(qp) if qp.exists() else None
    if args.waypoints == "none":
        campaigns = None
    elif args.waypoints == "all":
        campaigns = {"base", "aom", "fg", "foa"}
    elif args.waypoints:
        campaigns = set(args.waypoints.split(","))
    else:
        campaigns = set(ops.SKIP_PRESETS[args.preset].get("waypoints", ()))
    lines = ops.apply_skip(db, doc, quest_docs, args.preset, diffs,
                           set_level_to=args.level,
                           waypoint_campaigns=campaigns,
                           revere_factions=args.revere)
    backup.make_backup(root, note="cli-skip")
    path.write_bytes(gdc.write_character(doc))
    for d, qdoc in quest_docs.items():
        if qdoc is not None:
            qp = root / "main" / args.character / "levels_world001.map" / \
                ["Normal", "Elite", "Ultimate"][d] / "quests.gdd"
            qp.write_bytes(gdd.write_quests(qdoc))
    for ln in lines:
        print(" ", ln)
    print("Saved (backup made first).")


def cmd_backup(args):
    root = get_root(args)
    path = backup.make_backup(root, note="manual")
    print(f"Backup created: {path}")


def cmd_verify(args):
    root = get_root(args)
    from tools.roundtrip import main as roundtrip_main
    sys.exit(roundtrip_main(str(root)))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--save-root", help="override the save directory")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list").set_defaults(fn=cmd_list)
    p = sub.add_parser("info"); p.add_argument("character"); p.set_defaults(fn=cmd_info)
    p = sub.add_parser("dump"); p.add_argument("character"); p.set_defaults(fn=cmd_dump)
    p = sub.add_parser("set-level")
    p.add_argument("character"); p.add_argument("level", type=int)
    p.set_defaults(fn=cmd_set_level)
    p = sub.add_parser("set-money")
    p.add_argument("character"); p.add_argument("amount", type=int)
    p.set_defaults(fn=cmd_set_money)
    p = sub.add_parser("unlock-difficulty")
    p.add_argument("character"); p.add_argument("difficulty",
                                                choices=["normal", "elite", "ultimate"])
    p.set_defaults(fn=cmd_unlock_difficulty)
    p = sub.add_parser("forge")
    p.add_argument("character"); p.add_argument("record")
    p.add_argument("--prefix"); p.add_argument("--suffix")
    p.add_argument("--stack", type=int, default=1)
    p.set_defaults(fn=cmd_forge)
    p = sub.add_parser("search")
    p.add_argument("text"); p.add_argument("--limit", type=int, default=40)
    p.set_defaults(fn=cmd_search)
    p = sub.add_parser("skip", help="apply a story-skip preset")
    p.add_argument("character")
    p.add_argument("preset", choices=["fg", "aom", "foa"])
    p.add_argument("--level", type=int)
    p.add_argument("--difficulty", type=int, choices=[0, 1, 2])
    p.add_argument("--revere", action="store_true")
    p.add_argument("--waypoints",
                   help="'all', 'none', or comma list of base,aom,fg,foa "
                        "(default: the preset's own set)")
    p.set_defaults(fn=cmd_skip)
    sub.add_parser("learn-all-blueprints").set_defaults(fn=cmd_learn_all)
    sub.add_parser("backup").set_defaults(fn=cmd_backup)
    sub.add_parser("verify").set_defaults(fn=cmd_verify)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
