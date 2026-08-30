"""Backups: zip the entire save root before any write, keep a rolling set."""

from __future__ import annotations

import time
import zipfile
from pathlib import Path

KEEP_BACKUPS = 20


def backup_dir_for(save_root: Path) -> Path:
    return Path(save_root) / "gd-save-editor-backups"


def make_backup(save_root: Path, note: str = "") -> Path:
    """Zip main/ and the root stash/formula files into a timestamped archive."""
    save_root = Path(save_root)
    out_dir = backup_dir_for(save_root)
    out_dir.mkdir(exist_ok=True)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    suffix = f"-{note}" if note else ""
    out_path = out_dir / f"save-backup-{stamp}{suffix}.zip"
    with zipfile.ZipFile(out_path, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(save_root.glob("*.*")):
            if f.is_file() and f.suffix.lower() in (".gst", ".cst", ".dst", ".gsf", ".brd", ".cpn"):
                z.write(f, f.name)
        main = save_root / "main"
        if main.exists():
            for f in sorted(main.rglob("*")):
                if f.is_file():
                    z.write(f, f.relative_to(save_root))
    _prune(out_dir)
    return out_path


def _prune(out_dir: Path) -> None:
    backups = sorted(out_dir.glob("save-backup-*.zip"))
    while len(backups) > KEEP_BACKUPS:
        oldest = backups.pop(0)
        try:
            oldest.unlink()
        except OSError:
            break


def list_backups(save_root: Path) -> list[Path]:
    out_dir = backup_dir_for(save_root)
    if not out_dir.exists():
        return []
    return sorted(out_dir.glob("save-backup-*.zip"), reverse=True)


def restore_backup(save_root: Path, backup_path: Path) -> None:
    """Extract a backup zip over the save root (overwrites current files)."""
    with zipfile.ZipFile(backup_path) as z:
        z.extractall(save_root)
