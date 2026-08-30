"""gdsave — a library for reading and writing Grim Dawn save files and game databases.

Modules:
    codec     low-level encrypted stream reader/writer shared by all save formats
    gdc       player.gdc (character file)
    gdd       quests.gdd (per-difficulty quest/token state)
    gst       transfer.gst / character stash containers
    arz       database.arz reader (game item/skill/etc. records)
    arc       .arc archive reader (localization text, resources)
    gamedb    merged, indexed view of the game database with caching
    locations save-folder and game-folder discovery
    backup    zip backups of save data before any write
    ops       high-level editing operations (level, class, items, factions, ...)
"""

__version__ = "0.1.0"
