"""Shared editor state: save root, loaded documents, dirty tracking, saving."""

from __future__ import annotations

import shutil
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from gdsave import backup, gdc, gdd, gsf, gst, locations  # noqa: E402

DIFF_DIR_NAMES = ["Normal", "Elite", "Ultimate"]


class EditorState:
    def __init__(self):
        self.game_dir = locations.find_game_dir()
        self.db = None  # GameDB, loaded async by the app
        self.save_roots = locations.find_save_roots()
        self.root: Path | None = self.save_roots[0]["path"] if self.save_roots else None
        self.chars: list[dict] = []
        self.docs: dict[str, dict] = {}       # char dir name -> parsed doc
        self.quest_docs: dict[tuple[str, int], dict] = {}  # (char dir, diff) -> doc
        self.stash_doc: dict | None = None
        self.formulas_doc: dict | None = None
        self.dirty: set[str] = set()
        self.pending_renames: dict[str, str] = {}  # char dir name -> new character name
        if self.root:
            self.refresh_chars()

    # -- loading ------------------------------------------------------------

    def set_root(self, path: Path) -> None:
        self.root = Path(path)
        self.docs.clear()
        self.quest_docs.clear()
        self.stash_doc = None
        self.formulas_doc = None
        self.dirty.clear()
        self.pending_renames.clear()
        self.refresh_chars()

    def quest_file_path(self, char_dir_name: str, difficulty: int) -> Path:
        return (self.root / "main" / char_dir_name / "levels_world001.map"
                / DIFF_DIR_NAMES[difficulty] / "quests.gdd")

    def quest_doc(self, char_dir_name: str, difficulty: int) -> dict | None:
        key = (char_dir_name, difficulty)
        if key not in self.quest_docs:
            path = self.quest_file_path(char_dir_name, difficulty)
            if not path.exists():
                return None
            self.quest_docs[key] = gdd.load_quests(path)
        return self.quest_docs[key]

    def mark_quests_dirty(self, char_dir_name: str, difficulty: int) -> None:
        self.dirty.add(f"gdd:{char_dir_name}:{difficulty}")

    def refresh_chars(self) -> None:
        self.chars = locations.list_characters(self.root) if self.root else []

    def char_doc(self, char_dir_name: str) -> dict:
        if char_dir_name not in self.docs:
            path = self.root / "main" / char_dir_name / "player.gdc"
            self.docs[char_dir_name] = gdc.load_character(path)
        return self.docs[char_dir_name]

    def stash(self) -> dict | None:
        if self.stash_doc is None:
            p = self.root / "transfer.gst"
            if p.exists():
                try:
                    self.stash_doc = gst.load_stash(p)
                except Exception:
                    self.stash_doc = None
        return self.stash_doc

    def formulas(self) -> dict | None:
        if self.formulas_doc is None:
            p = self.root / "formulas.gst"
            if p.exists():
                try:
                    self.formulas_doc = gsf.load_formulas(p)
                except Exception:
                    self.formulas_doc = None
        return self.formulas_doc

    # -- dirty tracking / saving --------------------------------------------

    def mark_char_dirty(self, char_dir_name: str) -> None:
        self.dirty.add(f"char:{char_dir_name}")

    def mark_stash_dirty(self) -> None:
        self.dirty.add("stash")

    def mark_formulas_dirty(self) -> None:
        self.dirty.add("formulas")

    def has_changes(self) -> bool:
        return bool(self.dirty or self.pending_renames)

    def save_all(self) -> list[str]:
        """Back up, then write every dirty document. Returns actions performed."""
        if not self.has_changes():
            return []
        actions = []
        backup_path = backup.make_backup(self.root, note="pre-edit")
        actions.append(f"Backup created: {backup_path.name}")

        for key in sorted(self.dirty):
            if key.startswith("char:"):
                name = key.split(":", 1)[1]
                doc = self.docs[name]
                out = gdc.write_character(doc)
                path = self.root / "main" / name / "player.gdc"
                path.write_bytes(out)
                actions.append(f"Wrote {name}/player.gdc ({len(out)} bytes)")
            elif key.startswith("gdd:"):
                _, name, diff = key.split(":")
                qdoc = self.quest_docs.get((name, int(diff)))
                if qdoc is not None:
                    out = gdd.write_quests(qdoc)
                    self.quest_file_path(name, int(diff)).write_bytes(out)
                    actions.append(f"Wrote {name} {DIFF_DIR_NAMES[int(diff)]} quests.gdd")
            elif key == "stash" and self.stash_doc is not None:
                out = gst.write_stash(self.stash_doc)
                (self.root / "transfer.gst").write_bytes(out)
                actions.append(f"Wrote transfer.gst ({len(out)} bytes)")
            elif key == "formulas" and self.formulas_doc is not None:
                out = gsf.write_formulas(self.formulas_doc)
                (self.root / "formulas.gst").write_bytes(out)
                actions.append(f"Wrote formulas.gst ({len(out)} bytes)")

        # folder renames last (after files are written)
        for old_dir, new_name in self.pending_renames.items():
            src = self.root / "main" / old_dir
            dst = self.root / "main" / f"_{new_name}"
            if src != dst and src.exists() and not dst.exists():
                shutil.move(str(src), str(dst))
                actions.append(f"Renamed folder {old_dir} -> _{new_name}")

        self.dirty.clear()
        self.pending_renames.clear()
        self.docs.clear()
        self.quest_docs.clear()
        self.stash_doc = None
        self.formulas_doc = None
        self.refresh_chars()
        return actions
