"""Item Forge tab — search the game database and create any item."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from gdsave import ops
from gdsave.gamedb import ITEM_CATEGORIES

MAX_RESULTS = 400
MAX_AFFIX_RESULTS = 250

QUALITIES = ["Any", "Common", "Magical", "Rare", "Epic", "Legendary", "Quest"]


class AffixPicker(QGroupBox):
    """Search box + list for picking a prefix or suffix (or none)."""

    def __init__(self, title: str, state, kinds: tuple[str, ...]):
        super().__init__(title)
        self.state = state
        self.kinds = kinds
        self.selected_record = ""
        layout = QVBoxLayout(self)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search affixes... (leave empty for none)")
        self.search.textChanged.connect(self._refresh)
        layout.addWidget(self.search)
        self.listw = QListWidget()
        self.listw.currentItemChanged.connect(self._picked)
        layout.addWidget(self.listw)
        self.current_label = QLabel("Selected: none")
        layout.addWidget(self.current_label)
        clear = QPushButton("Clear selection")
        clear.clicked.connect(self._clear)
        layout.addWidget(clear)
        self._refresh()

    def _refresh(self):
        text = self.search.text().strip().lower()
        self.listw.blockSignals(True)
        self.listw.clear()
        if text:
            count = 0
            for a in self.state.db.affixes:
                if a["kind"] not in self.kinds:
                    continue
                if text in a["name"].lower() or text in a["record"].lower():
                    label = f"{a['name']}  [{a['classification'] or '?'} lv{a['level_req']}]"
                    item = QListWidgetItem(label)
                    item.setData(Qt.UserRole, a["record"])
                    item.setToolTip(a["record"])
                    self.listw.addItem(item)
                    count += 1
                    if count >= MAX_AFFIX_RESULTS:
                        break
        self.listw.blockSignals(False)

    def _picked(self, item, _prev):
        if item is None:
            return
        self.selected_record = item.data(Qt.UserRole)
        self.current_label.setText(f"Selected: {item.text()}")

    def _clear(self):
        self.selected_record = ""
        self.listw.clearSelection()
        self.current_label.setText("Selected: none")


class ForgeTab(QWidget):
    def __init__(self, state, char_dir: str | None, on_change):
        super().__init__()
        self.state = state
        self.char_dir = char_dir
        self.on_change = on_change

        layout = QHBoxLayout(self)

        # ------- left: item search -------
        left = QVBoxLayout()
        layout.addLayout(left, 3)
        filters = QHBoxLayout()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search items by name or record path...")
        self.search.textChanged.connect(self._refresh_results)
        filters.addWidget(self.search, 2)
        self.category = QComboBox()
        self.category.addItem("All categories")
        for cat in ITEM_CATEGORIES:
            self.category.addItem(cat)
        self.category.currentIndexChanged.connect(self._refresh_results)
        filters.addWidget(self.category, 1)
        self.quality = QComboBox()
        self.quality.addItems(QUALITIES)
        self.quality.currentIndexChanged.connect(self._refresh_results)
        filters.addWidget(self.quality, 1)
        left.addLayout(filters)

        self.results = QTableWidget(0, 4)
        self.results.setHorizontalHeaderLabels(["Name", "Type", "Quality", "Lv"])
        self.results.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.results.setSelectionBehavior(QTableWidget.SelectRows)
        self.results.setEditTriggers(QTableWidget.NoEditTriggers)
        self.results.itemSelectionChanged.connect(self._selection_changed)
        left.addWidget(self.results, 1)

        # ------- right: options -------
        right = QVBoxLayout()
        layout.addLayout(right, 2)

        self.selected_label = QLabel("Select an item on the left.")
        self.selected_label.setWordWrap(True)
        right.addWidget(self.selected_label)

        self.prefix_picker = AffixPicker("Prefix", state, ("prefix", "other"))
        self.suffix_picker = AffixPicker("Suffix", state, ("suffix", "other"))
        right.addWidget(self.prefix_picker, 1)
        right.addWidget(self.suffix_picker, 1)

        opts = QFormLayout()
        self.stack_spin = QSpinBox()
        self.stack_spin.setRange(1, 65535)
        opts.addRow("Stack count", self.stack_spin)
        self.seed_edit = QLineEdit()
        self.seed_edit.setPlaceholderText("random")
        opts.addRow("Seed (blank = random)", self.seed_edit)
        self.bonus_combo = QComboBox()
        self.bonus_combo.addItem("— relic completion bonus (random) —", "")
        self.bonus_combo.setEnabled(False)
        opts.addRow("Relic bonus", self.bonus_combo)
        self.target_combo = QComboBox()
        opts.addRow("Place into", self.target_combo)
        right.addLayout(opts)

        forge_btn = QPushButton("⚒ Forge item")
        forge_btn.setMinimumHeight(36)
        forge_btn.clicked.connect(self._forge)
        right.addWidget(forge_btn)

        self._refresh_targets()
        self._refresh_results()

    # ------- search -------

    def _refresh_results(self):
        db = self.state.db
        text = self.search.text().strip().lower()
        cat = self.category.currentText()
        quality = self.quality.currentText()
        self.results.setRowCount(0)
        count = 0
        for it in db.items:
            if cat != "All categories" and it["category"] != cat:
                continue
            if quality != "Any" and it["classification"] != quality:
                continue
            if text and text not in it["name"].lower() and text not in it["record"]:
                continue
            r = self.results.rowCount()
            self.results.insertRow(r)
            cells = [it["name"], it["type"], it["classification"] or "-",
                     str(it["level_req"] or it["item_level"] or "")]
            for c, val in enumerate(cells):
                cell = QTableWidgetItem(val)
                if c == 0:
                    cell.setData(Qt.UserRole, it)
                    cell.setToolTip(it["record"])
                self.results.setItem(r, c, cell)
            count += 1
            if count >= MAX_RESULTS:
                break

    def _selected_item_info(self):
        r = self.results.currentRow()
        if r < 0:
            return None
        return self.results.item(r, 0).data(Qt.UserRole)

    def _selection_changed(self):
        info = self._selected_item_info()
        if not info:
            return
        self.selected_label.setText(
            f"<b>{info['name']}</b><br>{info['record']}<br>"
            f"{info['classification'] or 'no quality'} — required level "
            f"{info['level_req'] or '?'} — max stack {info['max_stack']}")
        self.stack_spin.setValue(1)
        self.bonus_combo.clear()
        self.bonus_combo.addItem("— relic completion bonus (random) —", "")
        if info["type"] == "ItemArtifact":
            bonuses = ops.relic_completion_bonuses(self.state.db, info["record"])
            for rec, label in bonuses:
                self.bonus_combo.addItem(label, rec)
            self.bonus_combo.setEnabled(bool(bonuses))
        else:
            self.bonus_combo.setEnabled(False)

    # ------- targets -------

    def _refresh_targets(self):
        self.target_combo.clear()
        if self.char_dir:
            doc = self.state.char_doc(self.char_dir)
            stash = self.state.stash()
            for label, kind, cont in ops.iter_containers(doc, stash):
                self.target_combo.addItem(label)
        else:
            stash = self.state.stash()
            if stash:
                for i in range(len(stash["pages"])):
                    self.target_combo.addItem(f"Transfer stash {i + 1}")

    # ------- forge -------

    def _forge(self):
        info = self._selected_item_info()
        if not info:
            QMessageBox.information(self, "Forge", "Select an item first.")
            return
        seed_text = self.seed_edit.text().strip()
        seed = None
        if seed_text:
            try:
                seed = int(seed_text) & 0x7FFFFFFF
            except ValueError:
                QMessageBox.warning(self, "Forge", "Seed must be a number.")
                return
        relic_bonus = self.bonus_combo.currentData() or ""
        item = ops.forge_item(
            self.state.db, info["record"],
            prefix=self.prefix_picker.selected_record,
            suffix=self.suffix_picker.selected_record,
            seed=seed,
            stack=self.stack_spin.value(),
            relic_bonus=relic_bonus if info["type"] == "ItemArtifact" else "",
        )
        if info["type"] == "ItemArtifact" and relic_bonus:
            item["relic_completion_level"] = 4  # completed relic

        target = self.target_combo.currentText() or None
        try:
            if self.char_dir:
                doc = self.state.char_doc(self.char_dir)
                where = ops.add_item(doc, self.state.db, item,
                                     stash_doc=self.state.stash(),
                                     target_label=target)
            else:
                stash = self.state.stash()
                if stash is None:
                    raise ValueError("no transfer stash found")
                fake_doc = {"blocks": []}
                where = ops.add_item(fake_doc, self.state.db, item,
                                     stash_doc=stash, target_label=target)
        except ValueError as e:
            QMessageBox.warning(self, "Forge", str(e))
            return

        if where.startswith("Transfer stash"):
            self.state.mark_stash_dirty()
        elif self.char_dir:
            self.state.mark_char_dirty(self.char_dir)
        self.on_change()
        QMessageBox.information(
            self, "Forge",
            f"{info['name']} forged into {where}.\nClick 'Save changes' to write.")
