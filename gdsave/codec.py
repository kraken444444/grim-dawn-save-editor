"""Low-level codec for Grim Dawn save files (.gdc, .gdd, .gst).

Grim Dawn encrypts save files with a rolling XOR stream:

  - A 32-bit seed is stored in the first 4 bytes of the file, masked with
    0x55555555.
  - A 256-entry table is derived from the seed:
        val = seed
        for i in 0..255:  val = lo32(((val << 31) | (val >> 1)) * 39916801); table[i] = val
  - The stream state starts equal to the seed.  Every *ciphertext* byte b that
    passes through the stream (either direction) updates it:
        state = lo32(state ^ table[b])
  - A 32-bit read XORs the whole little-endian word against the current state
    *before* the state absorbs the word's 4 bytes (in file order); a single
    byte read XORs against the state and masks to the low byte.
  - Block payload lengths are XORed against the state but do NOT advance it.
  - Block checksums are the raw running state at that point in the stream,
    written unencrypted.

Because the state evolves from ciphertext, decrypt->encrypt with the same
starting state is always a byte-identical round trip regardless of how the
plaintext is chunked.  That property is used by the round-trip test suite to
verify parser completeness against real save files.
"""

from __future__ import annotations

import struct

SEED_MASK = 0x55555555
U32 = 0xFFFFFFFF


class GDFormatError(Exception):
    """Raised when a save file does not match the expected structure."""


def generate_table(seed: int) -> list[int]:
    table = []
    val = seed & U32
    for _ in range(256):
        val = (((val << 31) | (val >> 1)) * 39916801) & U32
        table.append(val)
    return table


class GDReader:
    """Decrypting reader over an in-memory save file."""

    def __init__(self, data: bytes):
        if len(data) < 8:
            raise GDFormatError("file too short to be a Grim Dawn save")
        self.data = data
        self.pos = 4
        self.seed = (struct.unpack_from("<I", data, 0)[0] ^ SEED_MASK) & U32
        self.state = self.seed
        self.table = generate_table(self.seed)

    # -- primitives ---------------------------------------------------------

    def remaining(self) -> int:
        return len(self.data) - self.pos

    def _need(self, n: int) -> None:
        if self.pos + n > len(self.data):
            raise GDFormatError(
                f"unexpected end of file at offset {self.pos} (wanted {n} more bytes)")

    def read_u32(self) -> int:
        self._need(4)
        cipher = struct.unpack_from("<I", self.data, self.pos)[0]
        val = (cipher ^ self.state) & U32
        table = self.table
        state = self.state
        for b in self.data[self.pos:self.pos + 4]:
            state ^= table[b]
        self.state = state & U32
        self.pos += 4
        return val

    def read_i32(self) -> int:
        val = self.read_u32()
        return val - 0x100000000 if val >= 0x80000000 else val

    def read_float(self) -> float:
        return struct.unpack("<f", struct.pack("<I", self.read_u32()))[0]

    def read_byte(self) -> int:
        self._need(1)
        cipher = self.data[self.pos]
        val = (cipher ^ self.state) & 0xFF
        self.state = (self.state ^ self.table[cipher]) & U32
        self.pos += 1
        return val

    def read_bool(self) -> bool:
        return self.read_byte() == 1

    def read_bytes(self, n: int) -> bytes:
        self._need(n)
        out = bytearray(n)
        table = self.table
        state = self.state
        data = self.data
        pos = self.pos
        for i in range(n):
            cipher = data[pos + i]
            out[i] = (cipher ^ state) & 0xFF
            state ^= table[cipher]
        self.state = state & U32
        self.pos += n
        return bytes(out)

    def read_str(self) -> str:
        n = self.read_u32()
        if n > self.remaining():
            raise GDFormatError(
                f"string length {n} at offset {self.pos} exceeds file size")
        return self.read_bytes(n).decode("latin-1")

    def read_wstr(self) -> str:
        n = self.read_u32()  # number of UTF-16 code units
        if 2 * n > self.remaining():
            raise GDFormatError(
                f"wide string length {n} at offset {self.pos} exceeds file size")
        return self.read_bytes(2 * n).decode("utf-16-le")

    # -- block framing ------------------------------------------------------

    def read_block_length(self) -> int:
        """Read a 32-bit value XORed against the state WITHOUT advancing it."""
        self._need(4)
        cipher = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return (cipher ^ self.state) & U32

    def read_u32_no_update(self) -> int:
        """Alias for the odd fields (e.g. transfer stash) that skip the state update."""
        return self.read_block_length()

    def begin_block(self, expected_id: int | None = None) -> tuple[int, int]:
        """Read a block header. Returns (block_id, expected_end_position)."""
        block_id = self.read_u32()
        length = self.read_block_length()
        end = self.pos + length
        if end > len(self.data):
            raise GDFormatError(
                f"block {block_id} at offset {self.pos - 8} claims length {length}, "
                f"which runs past end of file")
        if expected_id is not None and block_id != expected_id:
            raise GDFormatError(
                f"expected block {expected_id} but found block {block_id} "
                f"at offset {self.pos - 8}")
        return block_id, end

    def end_block(self, block_id: int, expected_end: int) -> None:
        if self.pos != expected_end:
            raise GDFormatError(
                f"block {block_id}: parser stopped at offset {self.pos}, "
                f"expected {expected_end} (off by {expected_end - self.pos})")
        self._need(4)
        checksum = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        if checksum != self.state:
            raise GDFormatError(
                f"block {block_id}: checksum mismatch at offset {self.pos - 4} "
                f"(file {checksum:#010x}, computed {self.state:#010x})")

    def verify_checksum(self) -> None:
        """Verify a bare running-state checksum (used after the .gdc header)."""
        self._need(4)
        checksum = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        if checksum != self.state:
            raise GDFormatError(
                f"header checksum mismatch at offset {self.pos - 4} "
                f"(file {checksum:#010x}, computed {self.state:#010x})")


class GDWriter:
    """Encrypting writer producing an in-memory save file."""

    def __init__(self, seed: int):
        self.seed = seed & U32
        self.state = self.seed
        self.table = generate_table(self.seed)
        self.buf = bytearray(struct.pack("<I", (self.seed ^ SEED_MASK) & U32))
        self._block_stack: list[tuple[int, int, int]] = []  # (id, len_pos, len_state)

    def getvalue(self) -> bytes:
        if self._block_stack:
            raise GDFormatError("unclosed block on writer")
        return bytes(self.buf)

    # -- primitives ---------------------------------------------------------

    def write_u32(self, val: int) -> None:
        cipher = (val ^ self.state) & U32
        raw = struct.pack("<I", cipher)
        self.buf += raw
        table = self.table
        state = self.state
        for b in raw:
            state ^= table[b]
        self.state = state & U32

    def write_i32(self, val: int) -> None:
        self.write_u32(val & U32)

    def write_float(self, val: float) -> None:
        self.write_u32(struct.unpack("<I", struct.pack("<f", val))[0])

    def write_byte(self, val: int) -> None:
        cipher = (val ^ self.state) & 0xFF
        self.buf.append(cipher)
        self.state = (self.state ^ self.table[cipher]) & U32

    def write_bool(self, val: bool) -> None:
        self.write_byte(1 if val else 0)

    def write_bytes(self, data: bytes) -> None:
        table = self.table
        state = self.state
        for b in data:
            cipher = (b ^ state) & 0xFF
            self.buf.append(cipher)
            state ^= table[cipher]
        self.state = state & U32

    def write_str(self, s: str) -> None:
        b = s.encode("latin-1")
        self.write_u32(len(b))
        self.write_bytes(b)

    def write_wstr(self, s: str) -> None:
        b = s.encode("utf-16-le")
        self.write_u32(len(b) // 2)  # number of UTF-16 code units
        self.write_bytes(b)

    # -- block framing ------------------------------------------------------

    def write_u32_no_update(self, val: int) -> None:
        cipher = (val ^ self.state) & U32
        self.buf += struct.pack("<I", cipher)

    def begin_block(self, block_id: int) -> None:
        self.write_u32(block_id)
        self._block_stack.append((block_id, len(self.buf), self.state))
        self.buf += b"\x00\x00\x00\x00"  # length placeholder (patched later)

    def end_block(self) -> None:
        block_id, len_pos, len_state = self._block_stack.pop()
        payload_len = len(self.buf) - len_pos - 4
        struct.pack_into("<I", self.buf, len_pos, (payload_len ^ len_state) & U32)
        self.buf += struct.pack("<I", self.state)  # checksum = raw running state

    def write_checksum(self) -> None:
        """Write a bare running-state checksum (used after the .gdc header)."""
        self.buf += struct.pack("<I", self.state)


def magic_u32(tag: str) -> int:
    """Pack a 4-char tag the way the game stores file magics (little-endian)."""
    b = tag.encode("ascii")
    return b[0] | (b[1] << 8) | (b[2] << 16) | (b[3] << 24)
