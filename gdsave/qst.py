""".qst quest definition files (inside Quests.arc) — QST2 format.

Unencrypted. Structure:
    magic "QST2", u32 version
    u32 block-length
    Quest {
        u32 uid, u32 flags,
        tasks: array of Task {
            u32 uid, u32 flags,
            on_accept:  array of Event,
            objectives: array of Objective,
            on_complete: array of Event,
            byte is_blocker, byte dont_propagate }
    }
    StringTables: array of { name: str, tags: array of str }   # per locale

Event     = { u32 flags, Conditions, actions: array of Action }
Objective = { u32 uid, u32 flags, Conditions, actions: array of Action }
Conditions = u32 count [, u32 oper, count x (u32 type + typed fields)]
Action     = u32 type, byte version, typed fields
Strings are u32-length-prefixed UTF-8.

We parse every condition/action so the stream stays aligned, but only the
fields the editor needs are retained (uids, names, give-token actions).
"""

from __future__ import annotations

import struct

from .codec import GDFormatError, magic_u32

QST_MAGIC = magic_u32("QST2")


class _R:
    def __init__(self, data: bytes):
        self.d = data
        self.p = 0

    def u32(self) -> int:
        v = struct.unpack_from("<I", self.d, self.p)[0]
        self.p += 4
        return v

    def i32(self) -> int:
        v = struct.unpack_from("<i", self.d, self.p)[0]
        self.p += 4
        return v

    def f32(self) -> float:
        v = struct.unpack_from("<f", self.d, self.p)[0]
        self.p += 4
        return v

    def byte(self) -> int:
        v = self.d[self.p]
        self.p += 1
        return v

    def s(self) -> str:
        n = self.u32()
        if self.p + n > len(self.d):
            raise GDFormatError("qst string overruns file")
        out = self.d[self.p:self.p + n].decode("utf-8", errors="replace")
        self.p += n
        return out

    def s_array(self) -> list[str]:
        return [self.s() for _ in range(self.u32())]

    def remaining(self) -> int:
        return len(self.d) - self.p


def _lua_args(r: _R) -> None:
    for _ in range(r.u32()):
        r.u32(); r.byte(); r.f32(); r.s()


# For each condition type: a consumer that reads the payload AFTER the
# common header (byte version + u32 comparison).
_CONDITIONS = {
    0: lambda r: (r.s(), r.byte()),                    # on-quest
    1: lambda r: (r.s(), r.u32(), r.byte()),           # quest-task-complete
    2: lambda r: r.u32(),                              # has-experience
    3: lambda r: r.u32(),                              # is-level
    4: lambda r: r.u32(),                              # is-difficulty
    5: lambda r: r.byte(),                             # is-hardcore
    6: lambda r: (r.s(), r.u32()),                     # has-faction
    7: lambda r: (r.s(), r.byte()),                    # has-token
    8: lambda r: r.u32(),                              # has-money
    9: lambda r: (r.s(), r.u32(), r.byte()),           # has-item
    10: lambda r: (r.s_array(), r.u32()),              # has-killed
    11: lambda r: (r.s(), r.u32(), r.u32(), r.byte()),  # has-quest-objective
    12: lambda r: (r.s(), _lua_args(r)),               # lua-script
    13: lambda r: r.byte(),                            # knows-player
    14: lambda r: (r.s(), r.u32(), r.byte()),          # on-quest-task
    15: lambda r: (r.s(), r.u32()),                    # used-quest-item
    16: lambda r: (r.s_array(), r.u32()),              # has-killed-proxy
    17: lambda r: None,                                # wait-for-completion
    18: lambda r: (r.s(), r.byte()),                   # server-has-token
    19: lambda r: (r.s(), r.byte()),                   # quest-blocked
    20: lambda r: (r.s(), r.byte()),                   # anyone-has-token
    21: lambda r: (r.s(), r.u32()),                    # check-random-value
    22: lambda r: r.u32(),                             # owns-dlc
    23: lambda r: r.u32(),                             # has-tribute
    24: lambda r: r.u32(),                             # earned-devotion
    25: lambda r: (r.u32(), r.byte()),                 # has-mastery
}

# For each action type: (token_kind, consumer after the byte version).
# token_kind: "give" / "remove" when the action grants/removes a story token.
_ACTIONS = {
    1: (None, lambda r: (r.s(), r.u32())),             # begin-quest-task
    2: (None, lambda r: r.s()),                        # complete-quest
    3: (None, lambda r: (r.s(), r.u32())),             # complete-quest-task
    4: (None, lambda r: r.u32()),                      # give-money
    5: (None, lambda r: (r.s(), r.u32())),             # give-faction
    6: (None, lambda r: (r.s(), r.u32())),             # give-item
    7: (None, lambda r: r.u32()),                      # give-level
    8: (None, lambda r: r.u32()),                      # give-experience
    9: ("give", lambda r: r.s()),                      # give-token
    10: ("remove", lambda r: r.s()),                   # remove-token
    11: (None, lambda r: (r.s(), _lua_args(r))),       # lua-script
    12: (None, lambda r: r.s()),                       # debug-print
    13: (None, lambda r: r.s()),                       # play-sound
    14: (None, lambda r: r.u32()),                     # play-animation
    15: (None, lambda r: r.u32()),                     # give-skill-point
    16: (None, lambda r: None),                        # open-merchant-window
    17: (None, lambda r: r.s()),                       # notification
    18: (None, lambda r: r.u32()),                     # give-attribute-point
    19: (None, lambda r: r.s()),                       # script-event
    20: (None, lambda r: (r.s(), r.u32())),            # give-random-item
    21: (None, lambda r: (r.s(), r.u32(), r.u32())),   # generate-random-value
    22: (None, lambda r: r.s()),                       # cast-skill
    23: (None, lambda r: r.s()),                       # unlock-faction
    24: (None, lambda r: (r.s(), r.u32())),            # set-faction
    25: (None, lambda r: r.u32()),                     # give-devotion
    26: (None, lambda r: r.u32()),                     # give-tribute
    27: (None, lambda r: r.u32()),                     # unlock-tutorial
    28: (None, lambda r: (r.s(), r.byte())),           # play-video
}


def _read_conditions(r: _R) -> None:
    count = r.u32()
    if count == 0:
        return
    r.u32()  # oper
    for _ in range(count):
        ctype = r.u32()
        consumer = _CONDITIONS.get(ctype)
        if consumer is None:
            raise GDFormatError(f"unknown qst condition type {ctype}")
        r.byte()  # version
        r.u32()   # comparison
        consumer(r)


def _read_actions(r: _R, sink: dict) -> None:
    for _ in range(r.u32()):
        atype = r.u32()
        entry = _ACTIONS.get(atype)
        if entry is None:
            raise GDFormatError(f"unknown qst action type {atype}")
        token_kind, consumer = entry
        r.byte()  # version
        val = consumer(r)
        if token_kind == "give":
            sink.setdefault("give_tokens", []).append(val)
        elif token_kind == "remove":
            sink.setdefault("remove_tokens", []).append(val)


def _read_event(r: _R, sink: dict) -> None:
    r.u32()  # flags
    _read_conditions(r)
    _read_actions(r, sink)


def parse_qst(data: bytes) -> dict:
    """Parse a .qst file into {uid, tasks:[{uid, give_tokens, ...}], name, ...}.

    The returned `walk_nodes` list mirrors the engine's string-binding walk
    order (quest, then per task: the task, its on-accept events, objectives,
    on-complete events) so display strings can be attached.
    """
    r = _R(data)
    if r.u32() != QST_MAGIC:
        raise GDFormatError("not a QST2 file")
    r.u32()  # version
    r.u32()  # block length (unverified, matches engine behavior)

    quest: dict = {"uid": r.u32(), "flags": r.u32(), "tasks": []}
    walk_nodes: list[dict] = [quest]
    quest["kind"] = "quest"

    for _ in range(r.u32()):
        task: dict = {"uid": r.u32(), "flags": r.u32(), "kind": "task"}
        walk_nodes.append(task)
        for _ in range(r.u32()):          # on-accept events
            ev = {"kind": "event"}
            walk_nodes.append(ev)
            _read_event(r, task)
        n_obj = r.u32()                   # objectives
        task["objective_count"] = n_obj
        for _ in range(n_obj):
            obj = {"kind": "objective", "uid": r.u32()}
            walk_nodes.append(obj)
            r.u32()  # flags
            _read_conditions(r)
            _read_actions(r, task)
        for _ in range(r.u32()):          # on-complete events
            ev = {"kind": "event"}
            walk_nodes.append(ev)
            _read_event(r, task)
        r.byte()  # is_blocker
        r.byte()  # dont_propagate
        quest["tasks"].append(task)

    # string tables
    tables = {}
    for _ in range(r.u32()):
        name = r.s()
        tables[name] = r.s_array()
    if r.remaining():
        raise GDFormatError(f"{r.remaining()} trailing bytes in qst file")

    # Bind the enUS strings: skip the first tag, then quest/event/objective
    # nodes take one string each, tasks take two (text + description).
    tags = tables.get("enUS") or (next(iter(tables.values())) if tables else [])
    pos = 1
    for node in walk_nodes:
        if pos >= len(tags):
            break
        if node["kind"] == "task":
            node["text"] = tags[pos]
            node["description"] = tags[pos + 1] if pos + 1 < len(tags) else ""
            pos += 2
        else:
            node["text"] = tags[pos]
            pos += 1

    quest["name"] = quest.get("text", "")
    return quest
