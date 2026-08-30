"""Round-trip verification: parse + rewrite every save file and demand
byte-identical output. Run against a COPY of the save directory.

Usage: python tools/roundtrip.py <save-dir>
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gdsave import gdc, gdd, gsf, gst
from gdsave.codec import GDFormatError

# Account-wide files whose formats we intentionally do not parse yet.
UNSUPPORTED = {"reagents", "transmutes", "leaderboard", "playmenu"}


def check(path: Path, parse, write) -> tuple[str, str]:
    data = path.read_bytes()
    try:
        doc = parse(data)
    except GDFormatError as e:
        return "PARSE-FAIL", str(e)
    except Exception as e:
        return "PARSE-CRASH", f"{type(e).__name__}: {e}"
    try:
        out = write(doc)
    except Exception as e:
        return "WRITE-CRASH", f"{type(e).__name__}: {e}"
    if out == data:
        notes = []
        if "data_version" in doc:
            notes.append(f"v{doc['data_version']}")
        for block in doc.get("blocks", []):
            if "_extra" in block:
                e = block["_extra"]
                notes.append(f"block{block['id']}+{e['kind']}[{len(e['values'])}]")
            if "_opaque" in block:
                e = block["_opaque"]
                notes.append(f"block{block['id']}=OPAQUE-{e['kind']}[{len(e['values'])}]")
        return "OK", " ".join(notes)
    if len(out) != len(data):
        return "MISMATCH", f"length {len(out)} vs {len(data)}"
    diff = next(i for i in range(len(data)) if data[i] != out[i])
    return "MISMATCH", f"first differing byte at offset {diff}/{len(data)}"


def main(save_dir: str) -> int:
    root = Path(save_dir)
    failures = 0
    rows = []
    for path in sorted(root.rglob("player.gdc")):
        rows.append((path.relative_to(root), *check(path, gdc.parse_character, gdc.write_character)))
    for path in sorted(root.rglob("quests.gdd")):
        rows.append((path.relative_to(root), *check(path, gdd.parse_quests, gdd.write_quests)))
    for pattern in ("*.gst", "*.cst", "*.dst"):
        for path in sorted(root.glob(pattern)):
            if path.stem in UNSUPPORTED:
                continue
            if path.stem == "formulas":
                rows.append((path.relative_to(root),
                             *check(path, gsf.parse_formulas, gsf.write_formulas)))
            else:
                rows.append((path.relative_to(root), *check(path, gst.parse_stash, gst.write_stash)))
    for rel, status, detail in rows:
        if status != "OK":
            failures += 1
        print(f"{status:<12} {str(rel):<70} {detail}")
    print(f"\n{len(rows) - failures}/{len(rows)} files round-trip byte-identical")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "."))
