"""UUID v7 (time-ordered) generator.

Per RFC 9562 §5.7, UUIDv7 has a Unix timestamp in the high 48 bits, version
and variant bits as required, and the remainder is random. This gives us
time-ordered ids — ideal for primary keys in time-series tables.

Python 3.12 stdlib does not have `uuid.uuid7`. We implement it here, picking
random bytes for the non-timestamp portion.

NOT used for security — only for primary-key index locality.
"""

from __future__ import annotations

import os
import time
import uuid


def uuid7() -> uuid.UUID:
    """Generate a UUIDv7.

    Layout (per RFC 9562 §5.7):
      - bits 0–47:   unix_ts_ms (48 bits)
      - bits 48–51:  version (4 bits) = 0b0111 (7)
      - bits 52–63:  random_a (12 bits)
      - bits 64–65:  variant (2 bits) = 0b10 (8, 9, a, b)
      - bits 66–127: random_b (62 bits)
    """
    ts_ms = int(time.time() * 1000) & ((1 << 48) - 1)

    rand = bytearray(os.urandom(10))  # 80 random bits
    # Build the 16-byte big-endian form.
    b = bytearray(16)
    # Bytes 0–5: timestamp (big-endian, 48 bits).
    for i in range(6):
        b[5 - i] = ts_ms & 0xFF
        ts_ms >>= 8
    # Byte 6: high nibble = version (7), low nibble = top 4 bits of random_a.
    b[6] = 0x70 | (rand[0] & 0x0F)
    # Byte 7: bottom 8 bits of random_a.
    b[7] = rand[1]
    # Byte 8: variant = 0b10xxxxxx; top 6 bits = random_b high.
    b[8] = 0x80 | (rand[2] & 0x3F)
    # Bytes 9–15: remaining 56 bits of random_b.
    b[9] = rand[3]
    b[10] = rand[4]
    b[11] = rand[5]
    b[12] = rand[6]
    b[13] = rand[7]
    b[14] = rand[8]
    b[15] = rand[9]
    return uuid.UUID(bytes=bytes(b))


def is_uuid7(value: uuid.UUID) -> bool:
    """Check whether a UUID is version 7."""
    return value.version == 7


__all__ = ["is_uuid7", "uuid7"]


def monkeypatch_uuid_module() -> None:
    """Attach `uuid.uuid7` to the stdlib `uuid` module.

    Useful for tests + for environments where callers expect the stdlib
    function name (e.g. SQLAlchemy default=callables).
    """
    if not hasattr(uuid, "uuid7"):
        uuid.uuid7 = uuid7  # type: ignore[attr-defined]


# Auto-patch on import — anywhere we use `default=uuid.uuid7` will work
# without further changes.
monkeypatch_uuid_module()