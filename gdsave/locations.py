"""Discovery of Grim Dawn installations and save locations."""

from __future__ import annotations

import json
import os
import re
import struct
import sys
from pathlib import Path

from .codec import GDFormatError, GDReader

GAME_ID = "219990"


def app_data_dir() -> Path:
    """Writable per-user directory for editor config, cache and logs."""
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    d = Path(base) / "GDSaveEditor"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _config_path() -> Path:
    return app_data_dir() / "config.json"


def load_config() -> dict:
    try:
        with open(_config_path(), "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_config(cfg: dict) -> None:
    try:
        with open(_config_path(), "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except OSError:
        pass


def set_game_dir_override(path: str | Path) -> None:
    cfg = load_config()
    cfg["game_dir"] = str(path)
    save_config(cfg)


def is_game_dir(path: Path) -> bool:
    return (Path(path) / "database" / "database.arz").exists()


def _steam_libraries() -> list[Path]:
    """All Steam library roots (main install + extra libraries)."""
    libs: list[Path] = []
    steam = _steam_path()
    if steam:
        libs.append(steam)
        vdf = steam / "steamapps" / "libraryfolders.vdf"
        if vdf.exists():
            try:
                text = vdf.read_text(encoding="utf-8", errors="replace")
                for m in re.finditer(r'"path"\s+"([^"]+)"', text):
                    p = Path(m.group(1).replace("\\\\", "\\"))
                    if p not in libs:
                        libs.append(p)
            except OSError:
                pass
    return libs


def find_game_dir() -> Path | None:
    """Locate the Grim Dawn install.

    Order: saved user choice, the folder this editor lives in (source
    checkout inside the game dir), every Steam library, common fallbacks.
    """
    cfg = load_config()
    override = cfg.get("game_dir")
    if override and is_game_dir(Path(override)):
        return Path(override)

    if not getattr(sys, "frozen", False):
        here = Path(__file__).resolve()
        for parent in here.parents:
            if is_game_dir(parent):
                return parent

    for lib in _steam_libraries():
        c = lib / "steamapps" / "common" / "Grim Dawn"
        if is_game_dir(c):
            return c

    for c in (Path(r"C:\Program Files (x86)\Steam\steamapps\common\Grim Dawn"),
              Path(r"C:\Program Files (x86)\GOG Galaxy\Games\Grim Dawn"),
              Path(r"C:\GOG Games\Grim Dawn")):
        if is_game_dir(c):
            return c
    return None


def _steam_path() -> Path | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            val, _ = winreg.QueryValueEx(key, "SteamPath")
            return Path(val)
    except OSError:
        return None


def find_save_roots() -> list[dict]:
    """Return possible save roots: [{'label', 'path', 'kind'}] (existing only).

    Grim Dawn stores saves either in Documents (cloud save OFF) or in Steam's
    userdata folder (cloud save ON).
    """
    roots = []
    docs = Path(os.path.expanduser("~")) / "Documents" / "My Games" / "Grim Dawn" / "save"
    onedrive = os.environ.get("OneDrive")
    doc_candidates = [docs]
    if onedrive:
        doc_candidates.append(Path(onedrive) / "Documents" / "My Games" / "Grim Dawn" / "save")
    for d in doc_candidates:
        if (d / "main").exists():
            roots.append({"label": f"Local saves ({d})", "path": d, "kind": "local"})

    steam = _steam_path()
    if steam:
        userdata = steam / "userdata"
        if userdata.exists():
            for user_dir in userdata.iterdir():
                save = user_dir / GAME_ID / "remote" / "save"
                if (save / "main").exists():
                    roots.append({"label": f"Steam cloud saves (user {user_dir.name})",
                                  "path": save, "kind": "cloud"})
    return roots


def read_character_header(path: Path) -> dict | None:
    """Cheap header-only read of a player.gdc for character listings."""
    try:
        data = path.read_bytes()
        r = GDReader(data)
        magic = r.read_u32()
        if magic != struct.unpack("<I", b"GDCX")[0]:
            return None
        r.read_u32()
        return {
            "path": path,
            "name": r.read_wstr(),
            "male": r.read_bool(),
            "class_tag": r.read_str(),
            "level": r.read_u32(),
            "hardcore": r.read_bool(),
            "expansion": r.read_byte(),
        }
    except (GDFormatError, OSError, Exception):
        return None


def list_characters(save_root: Path) -> list[dict]:
    chars = []
    main = Path(save_root) / "main"
    if not main.exists():
        return chars
    for char_dir in sorted(main.iterdir()):
        gdc_path = char_dir / "player.gdc"
        if char_dir.is_dir() and gdc_path.exists():
            hdr = read_character_header(gdc_path)
            if hdr:
                hdr["dir"] = char_dir
                chars.append(hdr)
    return chars
