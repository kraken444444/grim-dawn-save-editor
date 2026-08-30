"""Grim Dawn Save Editor — main application window."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtGui import QColor, QFont, QPalette
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout, QGroupBox,
    QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget,
    QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSpinBox, QSplitter,
    QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem,
    QVBoxLayout, QWidget,
)

from gdsave import backup, gdc, ops
from gdsave.gamedb import GameDB
from gui.forge import ForgeTab
from gui.state import DIFF_DIR_NAMES, EditorState

QUALITY_COLORS = {
    "Common": QColor(220, 220, 220),
    "Magical": QColor(250, 230, 120),
    "Rare": QColor(130, 220, 130),
    "Epic": QColor(120, 170, 255),
    "Legendary": QColor(200, 130, 255),
    "Quest": QColor(190, 90, 200),
    "Broken": QColor(150, 150, 150),
}


def item_display(db: GameDB | None, item: dict) -> tuple[str, str, str, str]:
    """Return (name, prefix, suffix, quality) for an item dict."""
    if db is None:
        return (item["basename"].rsplit("/", 1)[-1], "", "", "")
    rec = db.record(item["basename"])
    name = db.display_name(rec) if rec else item["basename"].rsplit("/", 1)[-1]
    quality = (rec.get("itemClassification", "") if rec else "") or ""
    prefix = suffix = ""
    if item.get("prefix_name"):
        prec = db.record(item["prefix_name"])
        tag = prec.get("lootRandomizerName") if prec else None
        prefix = (db.tag(tag) if tag else "") or item["prefix_name"].rsplit("/", 1)[-1]
    if item.get("suffix_name"):
        srec = db.record(item["suffix_name"])
        tag = srec.get("lootRandomizerName") if srec else None
        suffix = (db.tag(tag) if tag else "") or item["suffix_name"].rsplit("/", 1)[-1]
    return (name, prefix, suffix, quality)


class DBLoader(QThread):
    loaded = Signal(object)
    failed = Signal(str)
    progress = Signal(str)

    def __init__(self, game_dir):
        super().__init__()
        self.game_dir = game_dir

    def run(self):
        try:
            db = GameDB(self.game_dir, progress=lambda m: self.progress.emit(m))
            self.loaded.emit(db)
        except Exception as e:
            self.failed.emit(str(e))


# ---------------------------------------------------------------------------
# Character tab
# ---------------------------------------------------------------------------

class CharacterTab(QWidget):
    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        self._loading = True
        doc = state.char_doc(char_dir)
        db = state.db
        h = doc["header"]
        b1 = ops.block(doc, 1)
        b2 = ops.block(doc, 2)

        layout = QHBoxLayout(self)
        left = QFormLayout()
        right = QFormLayout()
        layout.addLayout(left, 1)
        layout.addLayout(right, 1)

        self.name_edit = QLineEdit(h["character_name"])
        self.name_edit.editingFinished.connect(self._name_changed)
        left.addRow("Name", self.name_edit)

        self.sex_combo = QComboBox()
        self.sex_combo.addItems(["Female", "Male"])
        self.sex_combo.setCurrentIndex(1 if h["male"] else 0)
        self.sex_combo.currentIndexChanged.connect(self._sex_changed)
        left.addRow("Sex", self.sex_combo)

        self.hardcore = QCheckBox()
        self.hardcore.setChecked(h["hardcore"])
        self.hardcore.toggled.connect(self._hardcore_changed)
        left.addRow("Hardcore", self.hardcore)

        max_level = db.playerlevels["max_level"] if db else 100
        self.level_spin = self._spin(1, max_level, doc["header"]["character_level"])
        self.level_spin.valueChanged.connect(self._level_changed)
        left.addRow(f"Level (max {max_level})", self.level_spin)

        self.xp_label = QLabel(f"{b2['experience']:,}")
        left.addRow("Experience", self.xp_label)

        self.iron_spin = self._spin(0, 2_000_000_000, b1["iron"])
        self.iron_spin.valueChanged.connect(self._field(b1, "iron", 1))
        left.addRow("Iron bits (money)", self.iron_spin)

        self.tribute_spin = self._spin(0, 1_000_000, b1["tributes"])
        self.tribute_spin.valueChanged.connect(self._field(b1, "tributes", 1))
        left.addRow("Crucible tributes", self.tribute_spin)

        self.diff_combo = QComboBox()
        self.diff_combo.addItems(ops.DIFFICULTIES)
        self.diff_combo.setCurrentIndex(min(b1["greatest_difficulty"], 2))
        self.diff_combo.currentIndexChanged.connect(self._difficulty_changed)
        left.addRow("Difficulty unlocked", self.diff_combo)

        self.attr_spin = self._spin(0, 10000, b2["attribute_points"])
        self.attr_spin.valueChanged.connect(self._field(b2, "attribute_points", 2))
        right.addRow("Unspent attribute points", self.attr_spin)

        self.skill_spin = self._spin(0, 10000, b2["skill_points"])
        self.skill_spin.valueChanged.connect(self._field(b2, "skill_points", 2))
        right.addRow("Unspent skill points", self.skill_spin)

        max_dev = db.playerlevels["max_devotion"] if db else 55
        self.devo_spin = self._spin(0, max_dev, b2["total_devotion_unlocked"])
        self.devo_spin.valueChanged.connect(self._devotion_changed)
        right.addRow(f"Devotion points earned (max {max_dev})", self.devo_spin)

        self.devo_unspent = QLabel(str(b2["devotion_points"]))
        right.addRow("Devotion unspent", self.devo_unspent)

        for attr, label in (("physique", "Physique"), ("cunning", "Cunning"),
                            ("spirit", "Spirit")):
            spin = QDoubleSpinBox()
            spin.setRange(0, 100000)
            spin.setDecimals(0)
            spin.setSingleStep(8)
            spin.setValue(b2[attr])
            spin.setKeyboardTracking(False)
            spin.valueChanged.connect(self._float_field(b2, attr))
            right.addRow(label, spin)

        btn = QPushButton("Revere all friendly factions")
        btn.clicked.connect(self._max_factions)
        right.addRow(btn)

        note = QLabel("Level changes auto-adjust XP and grant/remove the matching "
                      "attribute && skill points.\nHealth/energy are recalculated by "
                      "the game on load.")
        note.setWordWrap(True)
        right.addRow(note)
        self._loading = False

    def _spin(self, lo, hi, val):
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setValue(int(val))
        s.setKeyboardTracking(False)
        return s

    def _mark(self):
        if not self._loading:
            self.state.mark_char_dirty(self.char_dir)
            self.on_change()

    def _field(self, blk, key, _bid):
        def apply(val):
            if self._loading:
                return
            blk[key] = int(val)
            self._mark()
        return apply

    def _float_field(self, blk, key):
        def apply(val):
            if self._loading:
                return
            blk[key] = float(val)
            self._mark()
        return apply

    def _name_changed(self):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        new = self.name_edit.text().strip()
        if new and new != doc["header"]["character_name"]:
            doc["header"]["character_name"] = new
            self.state.pending_renames[self.char_dir] = new
            self._mark()

    def _sex_changed(self, idx):
        if self._loading:
            return
        self.state.char_doc(self.char_dir)["header"]["male"] = (idx == 1)
        self._mark()

    def _hardcore_changed(self, checked):
        if self._loading:
            return
        self.state.char_doc(self.char_dir)["header"]["hardcore"] = bool(checked)
        self._mark()

    def _level_changed(self, level):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        ops.set_level(doc, self.state.db, level)
        b2 = ops.block(doc, 2)
        self._loading = True
        self.xp_label.setText(f"{b2['experience']:,}")
        self.attr_spin.setValue(b2["attribute_points"])
        self.skill_spin.setValue(b2["skill_points"])
        self._loading = False
        self._mark()

    def _devotion_changed(self, total):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        ops.set_devotion_points(doc, self.state.db, total)
        self.devo_unspent.setText(str(ops.block(doc, 2)["devotion_points"]))
        self._mark()

    def _difficulty_changed(self, idx):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        b1 = ops.block(doc, 1)
        b1["greatest_difficulty"] = idx
        ops.unlock_difficulty(doc, idx)
        self._mark()

    def _max_factions(self):
        doc = self.state.char_doc(self.char_dir)
        ops.max_all_friendly_factions(doc, self.state.db)
        self._mark()
        QMessageBox.information(self, "Factions",
                                "All standard friendly factions set to Revered.")


# ---------------------------------------------------------------------------
# Classes & skills tab
# ---------------------------------------------------------------------------

class ClassesTab(QWidget):
    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        self._loading = True
        layout = QVBoxLayout(self)

        self.points_label = QLabel()
        layout.addWidget(self.points_label)

        mastery_box = QGroupBox("Masteries (classes)")
        self.mastery_layout = QFormLayout(mastery_box)
        layout.addWidget(mastery_box)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Skill", "Tier", "Level"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        layout.addWidget(self.tree, 1)

        btn_row = QHBoxLayout()
        respec_skills = QPushButton("Refund all class skill points")
        respec_skills.clicked.connect(self._respec_skills)
        btn_row.addWidget(respec_skills)
        respec_devo = QPushButton("Refund all devotion points")
        respec_devo.clicked.connect(self._respec_devotion)
        btn_row.addWidget(respec_devo)
        btn_row.addStretch(1)
        layout.addLayout(btn_row)

        self._rebuild()
        self._loading = False

    def _mark(self):
        if not self._loading:
            self.state.mark_char_dirty(self.char_dir)
            self.on_change()

    def _rebuild(self):
        was_loading = self._loading
        self._loading = True
        doc = self.state.char_doc(self.char_dir)
        db = self.state.db
        b2 = ops.block(doc, 2)
        self.points_label.setText(
            f"Unspent skill points: {b2['skill_points']}   |   "
            f"Devotion: {ops.count_devotion_spent(doc)} spent, "
            f"{b2['devotion_points']} unspent   |   Class: "
            f"{db.class_display_for_tag(doc['header']['player_class_tag'])}")

        while self.mastery_layout.rowCount():
            self.mastery_layout.removeRow(0)

        current = ops.mastery_numbers(doc)
        class_names = {c["number"]: c["name"] for c in db.classes}
        for slot in range(2):
            row = QHBoxLayout()
            combo = QComboBox()
            combo.addItem("— none —", 0)
            for c in db.classes:
                combo.addItem(c["name"], c["number"])
            num = current[slot] if slot < len(current) else 0
            combo.setCurrentIndex(
                next((i for i in range(combo.count()) if combo.itemData(i) == num), 0))
            level_spin = QSpinBox()
            level_spin.setRange(1, 50)
            level_spin.setKeyboardTracking(False)
            if num:
                entry = next(s for s in ops.mastery_entries(doc)
                             if f"playerclass{num:02d}" in s["skill_name"])
                level_spin.setValue(entry["level"])
            else:
                level_spin.setEnabled(False)
            combo.currentIndexChanged.connect(
                lambda _i, s=slot, cb=combo: self._mastery_changed(s, cb))
            level_spin.valueChanged.connect(
                lambda val, n=num: self._mastery_level_changed(n, val))
            row.addWidget(combo, 2)
            row.addWidget(QLabel("bar level"))
            row.addWidget(level_spin, 1)
            holder = QWidget()
            holder.setLayout(row)
            self.mastery_layout.addRow(f"Mastery {slot + 1}", holder)

        self.tree.clear()
        for num in current:
            cls = db.class_by_number(num)
            if not cls:
                continue
            top = QTreeWidgetItem([cls["name"], "", ""])
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            self.tree.addTopLevelItem(top)
            for sk in sorted(cls["skills"], key=lambda s: (s["tier"], s["name"])):
                child = QTreeWidgetItem([sk["name"], str(sk["tier"]), ""])
                top.addChild(child)
                spin = QSpinBox()
                cap = max(sk["max_level"], sk["ultimate_level"], 1)
                spin.setRange(0, cap)
                spin.setKeyboardTracking(False)
                spin.setValue(ops.skill_level(doc, sk["record"]))
                spin.valueChanged.connect(
                    lambda val, rec=sk["record"]: self._skill_changed(rec, val))
                self.tree.setItemWidget(child, 2, spin)
            top.setExpanded(True)
        self._loading = was_loading

    def _mastery_changed(self, slot, combo):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        db = self.state.db
        current = ops.mastery_numbers(doc)
        old = current[slot] if slot < len(current) else 0
        new = combo.itemData(combo.currentIndex())
        if new == old:
            return
        if old:
            resp = QMessageBox.question(
                self, "Change mastery",
                f"Remove {db.class_by_number(old)['name']} and all its skills "
                f"(points are refunded)?")
            if resp != QMessageBox.Yes:
                self._rebuild()
                return
            ops.remove_mastery(doc, db, old)
        if new:
            try:
                ops.add_mastery(doc, db, new, level=1)
            except ValueError as e:
                QMessageBox.warning(self, "Cannot add mastery", str(e))
        self._mark()
        self._rebuild()

    def _mastery_level_changed(self, class_num, level):
        if self._loading or not class_num:
            return
        doc = self.state.char_doc(self.char_dir)
        try:
            ops.set_mastery_level(doc, self.state.db, class_num, level)
        except ValueError:
            return
        self._mark()
        self._refresh_points()

    def _skill_changed(self, record, level):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        ops.set_skill_level(doc, self.state.db, record, level)
        self._mark()
        self._refresh_points()

    def _refresh_points(self):
        doc = self.state.char_doc(self.char_dir)
        b2 = ops.block(doc, 2)
        self.points_label.setText(
            f"Unspent skill points: {b2['skill_points']}   |   "
            f"Devotion: {ops.count_devotion_spent(doc)} spent, "
            f"{b2['devotion_points']} unspent   |   Class: "
            f"{self.state.db.class_display_for_tag(doc['header']['player_class_tag'])}")

    def _respec_skills(self):
        doc = self.state.char_doc(self.char_dir)
        refund = ops.respec_class_skills(doc, self.state.db)
        self._mark()
        self._rebuild()
        QMessageBox.information(self, "Respec", f"Refunded {refund} skill points.")

    def _respec_devotion(self):
        doc = self.state.char_doc(self.char_dir)
        refund = ops.respec_devotion(doc, self.state.db)
        self._mark()
        self._rebuild()
        QMessageBox.information(self, "Respec", f"Refunded {refund} devotion points.")


# ---------------------------------------------------------------------------
# Inventory tab (also used for the transfer stash)
# ---------------------------------------------------------------------------

class InventoryTab(QWidget):
    def __init__(self, state: EditorState, char_dir: str | None, on_change,
                 stash_only: bool = False):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        self.stash_only = stash_only
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        self.container_combo = QComboBox()
        top.addWidget(QLabel("Container:"))
        top.addWidget(self.container_combo, 1)
        layout.addLayout(top)

        self.table = QTableWidget(0, 6)
        self.table.setHorizontalHeaderLabels(
            ["Item", "Prefix", "Suffix", "Quality", "Stack", "Record"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(5, QHeaderView.Stretch)
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.table, 1)

        btns = QHBoxLayout()
        for label, fn in (("Duplicate", self._dupe), ("Delete", self._delete),
                          ("Set stack...", self._set_stack),
                          ("Reroll seed", self._reroll)):
            b = QPushButton(label)
            b.clicked.connect(fn)
            btns.addWidget(b)
        btns.addStretch(1)
        layout.addLayout(btns)

        self.container_combo.currentIndexChanged.connect(self._load_container)
        self._fill_containers()

    def _containers(self):
        out = []
        if not self.stash_only and self.char_dir:
            doc = self.state.char_doc(self.char_dir)
            stash = self.state.stash()
            for label, kind, cont in ops.iter_containers(doc, stash):
                out.append((label, kind, cont))
            b3 = gdc.get_block(doc, 3)
            if b3 and b3.get("has_data"):
                out.append(("Equipment", "equipment", b3))
                out.append(("Weapon sets", "weapons", b3))
        else:
            stash = self.state.stash()
            if stash:
                for i, page in enumerate(stash["pages"]):
                    out.append((f"Transfer stash {i + 1}", "tpage", page))
        return out

    def _fill_containers(self):
        self.container_combo.blockSignals(True)
        self.container_combo.clear()
        for label, kind, cont in self._containers():
            self.container_combo.addItem(label)
        self.container_combo.blockSignals(False)
        self._load_container()

    def _current(self):
        idx = self.container_combo.currentIndex()
        containers = self._containers()
        if 0 <= idx < len(containers):
            return containers[idx]
        return (None, None, None)

    def _items_of(self, kind, cont):
        if kind == "equipment":
            return [(ops.EQUIPMENT_SLOTS[i], it) for i, it in enumerate(cont["equipment"])]
        if kind == "weapons":
            out = []
            for wsi, ws in enumerate(cont["weapon_sets"]):
                for j, it in enumerate(ws["items"]):
                    out.append((f"Set {wsi + 1} slot {j + 1}", it))
            return out
        return [("", it) for it in cont["items"]]

    def _load_container(self):
        label, kind, cont = self._current()
        self.table.setRowCount(0)
        if cont is None:
            return
        db = self.state.db
        rows = self._items_of(kind, cont)
        for slot_label, item in rows:
            if not item["basename"]:
                continue
            r = self.table.rowCount()
            self.table.insertRow(r)
            name, prefix, suffix, quality = item_display(db, item)
            if slot_label:
                name = f"[{slot_label}] {name}"
            cells = [name, prefix, suffix, quality,
                     str(item.get("stack_count", 1)), item["basename"]]
            for c, text in enumerate(cells):
                cell = QTableWidgetItem(text)
                if quality in QUALITY_COLORS:
                    cell.setForeground(QUALITY_COLORS[quality])
                self.table.setItem(r, c, cell)
            self.table.item(r, 0).setData(Qt.UserRole, item)

    def _selected_item(self):
        r = self.table.currentRow()
        if r < 0:
            return None
        return self.table.item(r, 0).data(Qt.UserRole)

    def _mark(self):
        if self.stash_only or self.char_dir is None:
            self.state.mark_stash_dirty()
        else:
            label, kind, cont = self._current()
            if kind == "tpage":
                self.state.mark_stash_dirty()
            else:
                self.state.mark_char_dirty(self.char_dir)
        self.on_change()

    def _dupe(self):
        item = self._selected_item()
        label, kind, cont = self._current()
        if item is None or cont is None:
            return
        if kind in ("equipment", "weapons"):
            QMessageBox.information(self, "Duplicate",
                                    "Select the item in a bag or stash to duplicate it.")
            return
        clone = dict(item)
        clone["seed"] = ops.new_seed()
        fw, fh = ops.footprint_for_type(
            self.state.db.record_type(item["basename"]) or "")
        spot = ops.find_free_spot(kind, cont, fw, fh, label)
        if spot is None:
            QMessageBox.warning(self, "Duplicate", "No free space in this container.")
            return
        if kind in ("page", "tpage"):
            clone["x"], clone["y"] = float(spot[0]), float(spot[1])
        else:
            clone["x"], clone["y"] = spot
        cont["items"].append(clone)
        self._mark()
        self._load_container()

    def _delete(self):
        item = self._selected_item()
        label, kind, cont = self._current()
        if item is None or cont is None:
            return
        if kind in ("equipment", "weapons"):
            # blank the slot
            for coll in ([cont["equipment"]] if kind == "equipment"
                         else [ws["items"] for ws in cont["weapon_sets"]]):
                for i, it in enumerate(coll):
                    if it is item:
                        coll[i] = gdc.new_item("", 0)
                        coll[i]["attached"] = False
                        coll[i]["stack_count"] = 0
                        self._mark()
                        self._load_container()
                        return
            return
        cont["items"] = [it for it in cont["items"] if it is not item]
        self._mark()
        self._load_container()

    def _set_stack(self):
        item = self._selected_item()
        if item is None:
            return
        val, ok = QInputDialog.getInt(self, "Set stack", "Stack count:",
                                      item.get("stack_count", 1), 1, 65535)
        if ok:
            item["stack_count"] = val
            self._mark()
            self._load_container()

    def _reroll(self):
        item = self._selected_item()
        if item is None:
            return
        item["seed"] = ops.new_seed()
        if item.get("relic_name"):
            item["relic_seed"] = ops.new_seed()
        if item.get("augment_name"):
            item["augment_seed"] = ops.new_seed()
        self._mark()
        QMessageBox.information(self, "Seed", "Item stats rerolled (new random seed).")


# ---------------------------------------------------------------------------
# Factions tab
# ---------------------------------------------------------------------------

class FactionsTab(QWidget):
    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        self._loading = True
        layout = QVBoxLayout(self)
        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["Faction", "Reputation", "Standing", ""])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        all_btn = QPushButton("Revere all friendly factions")
        all_btn.clicked.connect(self._max_all)
        row.addWidget(all_btn)
        row.addStretch(1)
        layout.addLayout(row)
        self._rebuild()
        self._loading = False

    def _standing(self, value):
        current = "Neutral"
        for name, threshold in ops.REP_LEVELS:
            if value >= threshold:
                current = name
        if value <= -50001:
            current = "Nemesis"
        return current

    def _rebuild(self):
        doc = self.state.char_doc(self.char_dir)
        b13 = ops.block(doc, 13)
        factions = self.state.db.factions
        self.table.setRowCount(0)
        for f in factions:
            slot = f["slot"]
            if slot == 0 or slot >= len(b13["factions"]):
                continue
            fv = b13["factions"][slot]
            r = self.table.rowCount()
            self.table.insertRow(r)
            self.table.setItem(r, 0, QTableWidgetItem(f["name"]))
            spin = QSpinBox()
            spin.setRange(-200000, 200000)
            spin.setValue(int(fv["value"]))
            spin.setKeyboardTracking(False)
            standing_cell = QTableWidgetItem(self._standing(fv["value"]))
            spin.valueChanged.connect(
                lambda val, s=slot, cell=standing_cell: self._value_changed(s, val, cell))
            self.table.setCellWidget(r, 1, spin)
            self.table.setItem(r, 2, standing_cell)
            btn = QPushButton("Max")
            btn.clicked.connect(lambda _c, s=slot, sp=spin: sp.setValue(50000))
            self.table.setCellWidget(r, 3, btn)

    def _value_changed(self, slot, val, cell):
        if self._loading:
            return
        doc = self.state.char_doc(self.char_dir)
        ops.set_faction_value(doc, slot, float(val))
        cell.setText(self._standing(val))
        self.state.mark_char_dirty(self.char_dir)
        self.on_change()

    def _max_all(self):
        doc = self.state.char_doc(self.char_dir)
        ops.max_all_friendly_factions(doc, self.state.db)
        self.state.mark_char_dirty(self.char_dir)
        self.on_change()
        self._loading = True
        self._rebuild()
        self._loading = False


# ---------------------------------------------------------------------------
# Progress tab
# ---------------------------------------------------------------------------

class SkipPane(QWidget):
    """One-click story skip: complete campaign chains, tokens, waypoints, level."""

    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        layout = QVBoxLayout(self)

        box = QGroupBox("Skip to...")
        form = QFormLayout(box)
        self.preset_combo = QComboBox()
        for key in ("fg", "aom", "foa"):
            self.preset_combo.addItem(ops.SKIP_PRESETS[key]["label"], key)
        self.preset_combo.currentIndexChanged.connect(self._preset_changed)
        form.addRow("Preset", self.preset_combo)

        row = QHBoxLayout()
        self.diff_checks = []
        for i, d in enumerate(DIFF_DIR_NAMES):
            cb = QCheckBox(d)
            cb.setChecked(i == 0)
            self.diff_checks.append(cb)
            row.addWidget(cb)
        holder = QWidget()
        holder.setLayout(row)
        form.addRow("Difficulties", holder)

        lvl_row = QHBoxLayout()
        self.level_check = QCheckBox("Set level to")
        self.level_check.setChecked(True)
        self.level_spin = QSpinBox()
        self.level_spin.setRange(1, state.db.playerlevels["max_level"])
        self.level_spin.setValue(ops.SKIP_PRESETS["fg"]["level"])
        lvl_row.addWidget(self.level_check)
        lvl_row.addWidget(self.level_spin)
        lvl_row.addStretch(1)
        holder2 = QWidget()
        holder2.setLayout(lvl_row)
        form.addRow(holder2)

        from gdsave.gamedb import CAMPAIGN_LABELS
        wp_row = QHBoxLayout()
        self.wp_checks: dict[str, QCheckBox] = {}
        gate_counts = {}
        for g in state.db.riftgates:
            gate_counts[g["campaign"]] = gate_counts.get(g["campaign"], 0) + 1
        for key in ("base", "aom", "fg", "foa"):
            if gate_counts.get(key):
                cb = QCheckBox(f"{CAMPAIGN_LABELS[key]} ({gate_counts[key]})")
                self.wp_checks[key] = cb
                wp_row.addWidget(cb)
        wp_row.addStretch(1)
        wp_holder = QWidget()
        wp_holder.setLayout(wp_row)
        form.addRow("Unlock waypoints", wp_holder)
        self._set_waypoint_defaults("fg")

        self.fac_check = QCheckBox("Set friendly factions to Revered")
        form.addRow(self.fac_check)

        info = QLabel(
            "Completes the relevant main-quest chains (story tokens + quest log), "
            "leaving player-choice quests (cult pledge, Barrowholm) untouched. "
            "Waypoints unlock per campaign — the preset picks sensible defaults "
            "and you can toggle each expansion. Changes apply on 'Save changes'.")
        info.setWordWrap(True)
        form.addRow(info)

        apply_btn = QPushButton("Apply skip")
        apply_btn.setMinimumHeight(34)
        apply_btn.clicked.connect(self._apply)
        form.addRow(apply_btn)
        layout.addWidget(box)
        layout.addStretch(1)

    def _set_waypoint_defaults(self, preset_key: str):
        defaults = set(ops.SKIP_PRESETS[preset_key].get("waypoints", ()))
        for key, cb in self.wp_checks.items():
            cb.setChecked(key in defaults)

    def _preset_changed(self):
        key = self.preset_combo.currentData()
        self.level_spin.setValue(ops.SKIP_PRESETS[key]["level"])
        self._set_waypoint_defaults(key)

    def _apply(self):
        key = self.preset_combo.currentData()
        diffs = [i for i, cb in enumerate(self.diff_checks) if cb.isChecked()]
        if not diffs:
            QMessageBox.information(self, "Skip", "Pick at least one difficulty.")
            return
        doc = self.state.char_doc(self.char_dir)
        quest_docs = {d: self.state.quest_doc(self.char_dir, d) for d in diffs}
        campaigns = {k for k, cb in self.wp_checks.items() if cb.isChecked()}
        lines = ops.apply_skip(
            self.state.db, doc, quest_docs, key, diffs,
            set_level_to=self.level_spin.value() if self.level_check.isChecked() else None,
            waypoint_campaigns=campaigns or None,
            revere_factions=self.fac_check.isChecked())
        self.state.mark_char_dirty(self.char_dir)
        for d in diffs:
            if quest_docs.get(d) is not None:
                self.state.mark_quests_dirty(self.char_dir, d)
        self.on_change()
        QMessageBox.information(
            self, "Skip applied",
            "\n".join(lines) + "\n\nClick 'Save changes' to write to disk.")


class QuestLogPane(QWidget):
    """Full quest-state viewer with per-quest completion."""

    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.addWidget(QLabel("Difficulty:"))
        self.diff_combo = QComboBox()
        for i, d in enumerate(DIFF_DIR_NAMES):
            if state.quest_file_path(char_dir, i).exists():
                self.diff_combo.addItem(d, i)
        self.diff_combo.currentIndexChanged.connect(self._rebuild)
        top.addWidget(self.diff_combo)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter quests...")
        self.search.textChanged.connect(self._rebuild)
        top.addWidget(self.search, 1)
        layout.addLayout(top)

        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Quest / Task", "Type", "Status", "Raw state"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.Stretch)
        layout.addWidget(self.tree, 1)

        btns = QHBoxLayout()
        complete_btn = QPushButton("Mark selected quest completed")
        complete_btn.clicked.connect(self._complete_selected)
        btns.addWidget(complete_btn)
        self.count_label = QLabel()
        btns.addWidget(self.count_label)
        btns.addStretch(1)
        layout.addLayout(btns)
        self._rebuild()

    def _status_text(self, states):
        if all(s == 3 for s, _ in states):
            return "Completed / active"
        if any(s == 3 for s, _ in states):
            return "In progress"
        if all(s == 2 for s, _ in states):
            return "Auto-closed"
        return "Not accepted"

    def _rebuild(self):
        self.tree.clear()
        d = self.diff_combo.currentData()
        if d is None:
            self.count_label.setText("No quest file for this difficulty yet.")
            return
        qdoc = self.state.quest_doc(self.char_dir, d)
        if qdoc is None:
            return
        db = self.state.db
        text = self.search.text().strip().lower()
        qblock = next((b for b in qdoc["blocks"] if b["id"] == 11), None)
        quests = qblock["quests"] if qblock else []
        shown = 0
        for quest in quests:
            qdef = db.quests.get(quest["id1"])
            name = qdef["name"] if qdef else f"Unknown quest {quest['id1']}"
            kind = (qdef["kind"] if qdef else "?") + \
                ("" if not qdef else f" · {qdef['source']}")
            if text and text not in name.lower():
                continue
            states = [(t["state"], t["in_progress"]) for t in quest["tasks"]]
            top = QTreeWidgetItem([name, kind, self._status_text(states), ""])
            top.setData(0, Qt.UserRole, quest)
            font = top.font(0)
            font.setBold(True)
            top.setFont(0, font)
            for t in quest["tasks"]:
                tdef = None
                if qdef:
                    tdef = next((x for x in qdef["tasks"] if x["uid"] == t["id1"]), None)
                tname = (tdef["text"] if tdef and tdef["text"] else f"Task {t['id1']}")
                status = ("Done/active" if t["state"] == 3
                          else "Auto-closed" if t["state"] == 2 else "Not accepted")
                child = QTreeWidgetItem(
                    [tname, "task", status,
                     f"state={t['state']} progress={t['in_progress']} "
                     f"objectives={t['objectives']}"])
                top.addChild(child)
            self.tree.addTopLevelItem(top)
            shown += 1
        self.count_label.setText(f"{shown}/{len(quests)} quests shown")

    def _complete_selected(self):
        item = self.tree.currentItem()
        if item is None:
            return
        while item.parent():
            item = item.parent()
        quest = item.data(0, Qt.UserRole)
        if quest is None:
            return
        for t in quest["tasks"]:
            t["state"] = ops.TASK_STATE_DONE
            t["in_progress"] = 1
        d = self.diff_combo.currentData()
        # also grant the quest's tokens so world state matches
        qdef = self.state.db.quests.get(quest["id1"])
        if qdef:
            doc = self.state.char_doc(self.char_dir)
            ops.add_tokens(doc, self.state.quest_doc(self.char_dir, d), d,
                           ops.tokens_for_quest_defs([qdef]))
            self.state.mark_char_dirty(self.char_dir)
        self.state.mark_quests_dirty(self.char_dir, d)
        self.on_change()
        self._rebuild()


class TokensPane(QWidget):
    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change
        layout = QVBoxLayout(self)

        copy_box = QGroupBox("Copy story progress from another character")
        form = QFormLayout(copy_box)
        self.donor_combo = QComboBox()
        for ch in self.state.chars:
            if ch["dir"].name != char_dir:
                self.donor_combo.addItem(
                    f"{ch['name']} (level {ch['level']})", ch["dir"].name)
        form.addRow("Copy from", self.donor_combo)
        self.diff_checks = []
        row = QHBoxLayout()
        for i, d in enumerate(DIFF_DIR_NAMES):
            cb = QCheckBox(d)
            cb.setChecked(i == 0)
            self.diff_checks.append(cb)
            row.addWidget(cb)
        holder = QWidget()
        holder.setLayout(row)
        form.addRow("Difficulties", holder)
        info = QLabel("Copies quest states, waypoints, shrines, map exploration and "
                      "story tokens from the donor character. A backup is made first, "
                      "and everything is written immediately.")
        info.setWordWrap(True)
        form.addRow(info)
        go = QPushButton("Copy progress now")
        go.clicked.connect(self._copy_progress)
        form.addRow(go)
        layout.addWidget(copy_box)

        token_box = QGroupBox("Story tokens (advanced)")
        tlayout = QVBoxLayout(token_box)
        trow = QHBoxLayout()
        self.token_diff = QComboBox()
        self.token_diff.addItems(DIFF_DIR_NAMES)
        self.token_diff.currentIndexChanged.connect(self._load_tokens)
        trow.addWidget(QLabel("Difficulty:"))
        trow.addWidget(self.token_diff)
        trow.addStretch(1)
        tlayout.addLayout(trow)
        self.token_list = QListWidget()
        tlayout.addWidget(self.token_list, 1)
        arow = QHBoxLayout()
        self.token_edit = QLineEdit()
        self.token_edit.setPlaceholderText("TOKEN_NAME_TO_ADD")
        add_btn = QPushButton("Add token")
        add_btn.clicked.connect(self._add_token)
        del_btn = QPushButton("Remove selected")
        del_btn.clicked.connect(self._remove_token)
        arow.addWidget(self.token_edit, 1)
        arow.addWidget(add_btn)
        arow.addWidget(del_btn)
        tlayout.addLayout(arow)
        layout.addWidget(token_box, 1)
        self._load_tokens()

    def _load_tokens(self):
        d = self.token_diff.currentIndex()
        doc = self.state.char_doc(self.char_dir)
        self.token_list.clear()
        for t in ops.get_tokens(doc, d):
            self.token_list.addItem(t)

    def _add_token(self):
        token = self.token_edit.text().strip()
        if not token:
            return
        d = self.token_diff.currentIndex()
        doc = self.state.char_doc(self.char_dir)
        tokens = ops.get_tokens(doc, d)
        if token not in tokens:
            tokens.append(token)
            qdoc = self.state.quest_doc(self.char_dir, d)
            if qdoc is not None:
                from gdsave import gdd as gdd_mod
                qt = gdd_mod.get_tokens(qdoc)
                if qt is not None and token not in qt:
                    qt.append(token)
                self.state.mark_quests_dirty(self.char_dir, d)
            self.state.mark_char_dirty(self.char_dir)
            self.on_change()
        self._load_tokens()

    def _remove_token(self):
        item = self.token_list.currentItem()
        if not item:
            return
        token = item.text()
        d = self.token_diff.currentIndex()
        doc = self.state.char_doc(self.char_dir)
        tokens = ops.get_tokens(doc, d)
        if token in tokens:
            tokens.remove(token)
        qdoc = self.state.quest_doc(self.char_dir, d)
        if qdoc is not None:
            from gdsave import gdd as gdd_mod
            qt = gdd_mod.get_tokens(qdoc)
            if qt is not None and token in qt:
                qt.remove(token)
            self.state.mark_quests_dirty(self.char_dir, d)
        self.state.mark_char_dirty(self.char_dir)
        self.on_change()
        self._load_tokens()

    def _copy_progress(self):
        donor = self.donor_combo.currentData()
        if not donor:
            QMessageBox.warning(self, "Copy progress", "No donor character available.")
            return
        diffs = [i for i, cb in enumerate(self.diff_checks) if cb.isChecked()]
        if not diffs:
            return
        resp = QMessageBox.question(
            self, "Copy progress",
            f"Copy {', '.join(DIFF_DIR_NAMES[d] for d in diffs)} story progress from "
            f"{donor} to {self.char_dir}?\nA backup is made first; this writes "
            f"immediately and overwrites current quest state.")
        if resp != QMessageBox.Yes:
            return
        state = self.state
        backup.make_backup(state.root, note="pre-progress-copy")
        src_dir = state.root / "main" / donor / "levels_world001.map"
        dst_dir = state.root / "main" / self.char_dir / "levels_world001.map"
        copied = []
        for d in diffs:
            src = src_dir / DIFF_DIR_NAMES[d]
            dst = dst_dir / DIFF_DIR_NAMES[d]
            if src.exists():
                if dst.exists():
                    shutil.rmtree(dst)
                shutil.copytree(src, dst)
                copied.append(DIFF_DIR_NAMES[d])
        src_doc = state.char_doc(donor)
        dst_doc = state.char_doc(self.char_dir)
        ops.copy_progress_blocks(dst_doc, src_doc, diffs)
        out = gdc.write_character(dst_doc)
        (state.root / "main" / self.char_dir / "player.gdc").write_bytes(out)
        state.dirty.discard(f"char:{self.char_dir}")
        state.docs.pop(self.char_dir, None)
        state.quest_docs = {k: v for k, v in state.quest_docs.items()
                            if k[0] != self.char_dir}
        self.on_change()
        QMessageBox.information(
            self, "Copy progress",
            f"Copied quest folders ({', '.join(copied) or 'none found'}) and "
            f"waypoints/tokens/shrines. Saved immediately.")
        self._load_tokens()


class ProgressTab(QWidget):
    """Story skip presets, quest log viewer, and token/copy tools."""

    def __init__(self, state: EditorState, char_dir: str, on_change):
        super().__init__()
        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        tabs.addTab(SkipPane(state, char_dir, on_change), "🚀 Story skip")
        tabs.addTab(QuestLogPane(state, char_dir, on_change), "Quest log")
        tabs.addTab(TokensPane(state, char_dir, on_change), "Tokens && copy")
        layout.addWidget(tabs)


# ---------------------------------------------------------------------------
# Blueprints tab (account-wide)
# ---------------------------------------------------------------------------

class BlueprintsTab(QWidget):
    def __init__(self, state: EditorState, on_change):
        super().__init__()
        self.state = state
        self.on_change = on_change
        layout = QVBoxLayout(self)
        self.info = QLabel()
        layout.addWidget(self.info)
        self.listw = QListWidget()
        layout.addWidget(self.listw, 1)
        btn = QPushButton("Learn ALL blueprints")
        btn.clicked.connect(self._learn_all)
        layout.addWidget(btn)
        self._rebuild()

    def _rebuild(self):
        fdoc = self.state.formulas()
        db = self.state.db
        if fdoc is None:
            self.info.setText("No formulas.gst found in this save location.")
            return
        from gdsave import gsf
        known = gsf.known_records(fdoc)
        total = len(db.blueprints)
        self.info.setText(f"Known blueprints: {len(known)}  |  In game database: {total}")
        self.listw.clear()
        for bp in db.blueprints:
            mark = "✓" if bp["record"] in known else "✗"
            self.listw.addItem(f"{mark}  {bp['name']}")

    def _learn_all(self):
        fdoc = self.state.formulas()
        if fdoc is None:
            return
        added = ops.learn_all_blueprints(fdoc, self.state.db)
        self.state.mark_formulas_dirty()
        self.on_change()
        self._rebuild()
        QMessageBox.information(self, "Blueprints",
                                f"Added {added} blueprints. Click 'Save changes' to write.")


# ---------------------------------------------------------------------------
# Main window
# ---------------------------------------------------------------------------

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Grim Dawn Save Editor")
        self.resize(1280, 800)
        self.state = EditorState()

        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)

        top = QHBoxLayout()
        top.addWidget(QLabel("Save location:"))
        self.root_combo = QComboBox()
        for r in self.state.save_roots:
            self.root_combo.addItem(r["label"], str(r["path"]))
        self.root_combo.currentIndexChanged.connect(self._root_changed)
        top.addWidget(self.root_combo, 1)
        reload_btn = QPushButton("Reload")
        reload_btn.clicked.connect(self._reload)
        top.addWidget(reload_btn)
        self.save_btn = QPushButton("💾 Save changes")
        f = QFont()
        f.setBold(True)
        self.save_btn.setFont(f)
        self.save_btn.clicked.connect(self._save)
        top.addWidget(self.save_btn)
        backups_btn = QPushButton("Backups...")
        backups_btn.clicked.connect(self._restore_backup)
        top.addWidget(backups_btn)
        root_layout.addLayout(top)

        warn = QLabel("⚠ Close Grim Dawn (or sit at the main menu) before saving. "
                      "A zip backup of the entire save folder is made before every write.")
        warn.setStyleSheet("color: #e0b040;")
        root_layout.addWidget(warn)

        self.splitter = QSplitter()
        root_layout.addWidget(self.splitter, 1)

        self.char_list = QListWidget()
        self.char_list.currentRowChanged.connect(self._char_selected)
        self.splitter.addWidget(self.char_list)

        self.tabs = QTabWidget()
        self.splitter.addWidget(self.tabs)
        self.splitter.setSizes([280, 1000])

        self.status_label = QLabel("Loading game database...")
        self.statusBar().addWidget(self.status_label, 1)

        self._fill_char_list()
        self.tabs.addTab(QLabel("Loading the game database (first run takes ~10s)..."),
                         "Please wait")

        self.loader = DBLoader(self.state.game_dir)
        self.loader.progress.connect(self.status_label.setText)
        self.loader.loaded.connect(self._db_ready)
        self.loader.failed.connect(
            lambda msg: QMessageBox.critical(self, "Database error", msg))
        self.loader.start()

    # -- helpers ------------------------------------------------------------

    def _fill_char_list(self):
        self.char_list.blockSignals(True)
        self.char_list.clear()
        db = self.state.db
        for ch in self.state.chars:
            cls = ""
            if db:
                cls = db.class_display_for_tag(ch["class_tag"]) or "No class"
            hc = "  [HC]" if ch["hardcore"] else ""
            item = QListWidgetItem(f"{ch['name']}\n   level {ch['level']} {cls}{hc}")
            item.setData(Qt.UserRole, ch["dir"].name)
            self.char_list.addItem(item)
        acct = QListWidgetItem("🏦 Account: transfer stash && blueprints")
        acct.setData(Qt.UserRole, "::account::")
        self.char_list.addItem(acct)
        self.char_list.blockSignals(False)

    def _db_ready(self, db):
        self.state.db = db
        self.status_label.setText(
            f"Game database ready: {len(db.items)} items, {len(db.affixes)} affixes, "
            f"{len(db.classes)} classes.")
        self._fill_char_list()
        if self.state.chars:
            self.char_list.setCurrentRow(0)
        else:
            self.tabs.clear()
            self.tabs.addTab(QLabel("No characters found in this save location."), "Info")

    def _on_change(self):
        n = len(self.state.dirty) + len(self.state.pending_renames)
        self.save_btn.setText(f"💾 Save changes ({n})" if n else "💾 Save changes")

    def _char_selected(self, row):
        if self.state.db is None or row < 0:
            return
        item = self.char_list.item(row)
        key = item.data(Qt.UserRole)
        self.tabs.clear()
        try:
            if key == "::account::":
                self.tabs.addTab(InventoryTab(self.state, None, self._on_change,
                                              stash_only=True), "Transfer stash")
                self.tabs.addTab(ForgeTab(self.state, None, self._on_change),
                                 "Item forge")
                self.tabs.addTab(BlueprintsTab(self.state, self._on_change),
                                 "Blueprints")
            else:
                self.tabs.addTab(CharacterTab(self.state, key, self._on_change),
                                 "Character")
                self.tabs.addTab(ClassesTab(self.state, key, self._on_change),
                                 "Classes && Skills")
                self.tabs.addTab(InventoryTab(self.state, key, self._on_change),
                                 "Inventory && Stash")
                self.tabs.addTab(ForgeTab(self.state, key, self._on_change),
                                 "Item forge")
                self.tabs.addTab(FactionsTab(self.state, key, self._on_change),
                                 "Factions")
                self.tabs.addTab(ProgressTab(self.state, key, self._on_change),
                                 "Progress && Quests")
        except Exception as e:
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "Load error",
                                 f"Could not load this character:\n{e}")

    def _root_changed(self, idx):
        path = self.root_combo.itemData(idx)
        if path:
            self.state.set_root(Path(path))
            self._fill_char_list()

    def _reload(self):
        if self.state.has_changes():
            resp = QMessageBox.question(self, "Discard changes",
                                        "Unsaved changes will be lost. Reload anyway?")
            if resp != QMessageBox.Yes:
                return
        self.state.set_root(self.state.root)
        self._fill_char_list()
        self._on_change()
        if self.state.chars:
            self.char_list.setCurrentRow(0)

    @staticmethod
    def _game_running() -> bool:
        import subprocess
        try:
            out = subprocess.run(
                ["tasklist", "/FI", "IMAGENAME eq Grim Dawn.exe", "/NH"],
                capture_output=True, text=True, timeout=10,
                creationflags=0x08000000)  # CREATE_NO_WINDOW
            return "Grim Dawn.exe" in out.stdout
        except Exception:
            return False

    def _save(self):
        if not self.state.has_changes():
            self.status_label.setText("Nothing to save.")
            return
        if self._game_running():
            resp = QMessageBox.warning(
                self, "Grim Dawn is running",
                "Grim Dawn is currently running. If a character is loaded, the "
                "game will overwrite your edits when it saves.\n\nSave anyway?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)
            if resp != QMessageBox.Yes:
                return
        try:
            actions = self.state.save_all()
        except Exception as e:
            import traceback
            traceback.print_exc()
            QMessageBox.critical(self, "Save failed", str(e))
            return
        self._fill_char_list()
        self._on_change()
        self.status_label.setText(" | ".join(actions[-3:]))
        QMessageBox.information(self, "Saved", "\n".join(actions))
        if self.state.chars:
            self.char_list.setCurrentRow(0)

    def _restore_backup(self):
        backups = backup.list_backups(self.state.root)
        if not backups:
            QMessageBox.information(self, "Backups", "No backups yet. One is created "
                                    "automatically before every save.")
            return
        names = [b.name for b in backups]
        name, ok = QInputDialog.getItem(self, "Restore backup",
                                        "Restore which backup? (overwrites current saves)",
                                        names, 0, False)
        if not ok:
            return
        resp = QMessageBox.warning(
            self, "Restore backup",
            f"Really restore {name}?\nCurrent save files will be overwritten.",
            QMessageBox.Yes | QMessageBox.No)
        if resp == QMessageBox.Yes:
            backup.restore_backup(self.state.root, backup.backup_dir_for(self.state.root) / name)
            self._reload()
            QMessageBox.information(self, "Backups", "Backup restored.")


def _install_crash_log():
    """Write unhandled exceptions to a log and show them, instead of dying
    silently (the packaged app has no console)."""
    import traceback
    from gdsave.locations import app_data_dir

    def hook(exc_type, exc, tb):
        text = "".join(traceback.format_exception(exc_type, exc, tb))
        try:
            with open(app_data_dir() / "error.log", "a", encoding="utf-8") as f:
                f.write(text + "\n" + "-" * 60 + "\n")
        except OSError:
            pass
        sys.__excepthook__(exc_type, exc, tb)
        try:
            QMessageBox.critical(
                None, "Grim Dawn Save Editor — unexpected error",
                f"{exc}\n\nDetails were written to:\n{app_data_dir() / 'error.log'}")
        except Exception:
            pass

    sys.excepthook = hook


def _ensure_game_dir(app) -> bool:
    """Locate the Grim Dawn install, asking the user on first run if needed."""
    from PySide6.QtWidgets import QFileDialog
    from gdsave import locations

    if locations.find_game_dir() is not None:
        return True
    QMessageBox.information(
        None, "Locate Grim Dawn",
        "The editor needs your Grim Dawn installation folder to read the "
        "game's item and quest database.\n\nIt could not be found "
        "automatically — please select the folder that contains "
        "'Grim Dawn.exe' (usually Steam\\steamapps\\common\\Grim Dawn).")
    while True:
        chosen = QFileDialog.getExistingDirectory(None, "Select your Grim Dawn folder")
        if not chosen:
            return False
        if locations.is_game_dir(Path(chosen)):
            locations.set_game_dir_override(chosen)
            return True
        QMessageBox.warning(
            None, "Not a Grim Dawn folder",
            "That folder does not contain database\\database.arz.\n"
            "Please select the Grim Dawn installation folder itself.")


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    _install_crash_log()
    palette = QPalette()
    palette.setColor(QPalette.Window, QColor(45, 45, 48))
    palette.setColor(QPalette.WindowText, QColor(230, 230, 230))
    palette.setColor(QPalette.Base, QColor(30, 30, 32))
    palette.setColor(QPalette.AlternateBase, QColor(45, 45, 48))
    palette.setColor(QPalette.Text, QColor(230, 230, 230))
    palette.setColor(QPalette.Button, QColor(60, 60, 64))
    palette.setColor(QPalette.ButtonText, QColor(230, 230, 230))
    palette.setColor(QPalette.Highlight, QColor(180, 120, 40))
    palette.setColor(QPalette.HighlightedText, QColor(20, 20, 20))
    palette.setColor(QPalette.ToolTipBase, QColor(60, 60, 64))
    palette.setColor(QPalette.ToolTipText, QColor(230, 230, 230))
    app.setPalette(palette)

    selftest = "--selftest" in sys.argv
    if not selftest and not _ensure_game_dir(app):
        sys.exit(1)

    win = MainWindow()
    win.show()

    if selftest:
        from PySide6.QtCore import QTimer
        state = {"ticks": 0}

        def report(msg):
            from gdsave.locations import app_data_dir
            try:
                print(msg)
            except Exception:
                pass
            try:
                (app_data_dir() / "selftest.log").write_text(msg, encoding="utf-8")
            except OSError:
                pass

        def tick():
            state["ticks"] += 1
            if win.state.db is not None:
                report(f"SELFTEST OK: db ready, {len(win.state.chars)} characters, "
                       f"{len(win.state.db.items)} items, "
                       f"{len(win.state.db.riftgates)} riftgates")
                app.exit(0)
            elif state["ticks"] > 1200:  # 2 minutes
                report("SELFTEST TIMEOUT")
                app.exit(2)

        timer = QTimer()
        timer.timeout.connect(tick)
        timer.start(100)

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
