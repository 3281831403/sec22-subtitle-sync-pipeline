"""Filing, scoring and compact persistence for cue records.

Every accepted item is filed under the target tracks whose ceilings it can
survive (``chars`` / ``cps`` / ``offset``).  Each track's posting list is
kept in answer order -- best alignment score first, cue name as the tie
breaker -- so a request is answered by walking a prefix instead of scanning
the whole table.

The score is the shared alignment model used by the independent checker::

    score = clamp(1000 - offset // 25 - chars // 2 - cps * 3, 0, 1000)

It is integer valued and, notably, does not depend on the target track.

Persistence is a small deterministic binary format (magic ``SUB1`` plus a
bit-packed record stream).  It is deliberately dense: the two-hundred-cue
structure must fit under a few kilobytes and the two-thousand-cue structure
under its ten-times budget.  The format carries no wall clock and no
randomness, so serialising a restored structure reproduces the exact bytes.

One abstract unit is charged per filed item (one record passes the whole
four-track filing pass).
"""

from __future__ import annotations

import struct

from . import Meter

TRACKS = (
    {"name": "t_srt", "chars": 42, "cps": 20, "offset": 2000},
    {"name": "t_ja", "chars": 32, "cps": 15, "offset": 4000},
    {"name": "t_wide", "chars": 84, "cps": 25, "offset": 8000},
    {"name": "t_open", "chars": 120, "cps": 40, "offset": 30000},
)

TRACK_BY_NAME = {tgt["name"]: tgt for tgt in TRACKS}


SCORE_MAX = 1000
SCORE_MIN = 0

_MAGIC = "SUB1"
_MAGIC_BYTES = _MAGIC.encode("ascii")
_FORMAT_VERSION = 1

# Cue alphabet from the manifest cue grammar: lowercase letters, digits and
# underscore (37 symbols fit in six bits).
_CUE_ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789_"
_CUE_CODE = {ch: i for i, ch in enumerate(_CUE_ALPHABET)}
_LANG_ORDER = ("en", "ja", "fr", "de", "es")
_LANG_CODE = {name: i for i, name in enumerate(_LANG_ORDER)}

# Bit widths for the packed numeric segments.
_BITS_CUE_LEN = 4   # stores cue length - 2 (lengths 2..16)
_BITS_CUE_CHAR = 6
_BITS_LANG = 3
_BITS_CHARS = 7     # stores chars - 1  (1..120)
_BITS_CPS = 6       # stores cps - 1    (1..60)
_BITS_OFFSET = 20   # 0..600000
_BITS_MS = 22       # stores ms - 200   (200..3600000)
_MS_FLOOR = 200


def score_of(record, tgt=None):
    """Predicted alignment score for one item.

    ``tgt`` is accepted for API compatibility; the shared score model is
    track independent.  Returns a plain ``int`` clamped to ``[0, 1000]``.
    """
    score = (
        SCORE_MAX
        - record["offset"] // 25
        - record["chars"] // 2
        - record["cps"] * 3
    )
    if score < SCORE_MIN:
        return SCORE_MIN
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def feeds(record, tgt):
    """True when the item satisfies every ceiling of the target track."""
    return (
        record["chars"] <= tgt["chars"]
        and record["cps"] <= tgt["cps"]
        and record["offset"] <= tgt["offset"]
    )


class _BitWriter:
    """MSB-first bit packer that flushes whole bytes."""

    __slots__ = ("_buf", "_cur", "_nbits")

    def __init__(self):
        self._buf = bytearray()
        self._cur = 0
        self._nbits = 0

    def write(self, value, bits):
        for shift in range(bits - 1, -1, -1):
            self._cur = (self._cur << 1) | ((value >> shift) & 1)
            self._nbits += 1
            if self._nbits == 8:
                self._buf.append(self._cur & 0xFF)
                self._cur = 0
                self._nbits = 0

    def bytes(self):
        if self._nbits:
            self._buf.append((self._cur << (8 - self._nbits)) & 0xFF)
        return bytes(self._buf)


class _BitReader:
    """MSB-first bit reader over a packed byte stream."""

    __slots__ = ("_data", "_pos", "_cur", "_nbits")

    def __init__(self, data):
        self._data = data
        self._pos = 0
        self._cur = 0
        self._nbits = 0

    def read(self, bits):
        value = 0
        for _ in range(bits):
            if self._nbits == 0:
                self._cur = self._data[self._pos]
                self._pos += 1
                self._nbits = 8
            value = (value << 1) | ((self._cur >> 7) & 1)
            self._cur = (self._cur << 1) & 0xFF
            self._nbits -= 1
        return value


def _make_structure(records):
    """Build the track posting lists in answer order."""
    scores = [score_of(record) for record in records]
    postings = {tgt["name"]: [] for tgt in TRACKS}
    for rid, record in enumerate(records):
        for tgt in TRACKS:
            if feeds(record, tgt):
                postings[tgt["name"]].append(rid)
    for name, ids in postings.items():
        # Stable sort over ascending record ids reproduces the reference
        # ordering for equal (score, cue) pairs.
        ids.sort(key=lambda rid: (-scores[rid], records[rid]["cue"]))
    return {
        "records": list(records),
        "tracks": [dict(tgt) for tgt in TRACKS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every accepted item under the tracks that can carry it.

    One unit is charged per filed record; the four-track eligibility pass and
    the ranked ordering happen inside that single filing pass.
    """
    meter = meter if meter is not None else Meter()
    meter.charge(len(records))
    return _make_structure(records)


def _pack_records(records):
    writer = _BitWriter()
    for record in records:
        cue = record["cue"]
        writer.write(len(cue) - 2, _BITS_CUE_LEN)
        for ch in cue:
            writer.write(_CUE_CODE[ch], _BITS_CUE_CHAR)
        writer.write(_LANG_CODE[record["lang"]], _BITS_LANG)
        writer.write(record["chars"] - 1, _BITS_CHARS)
        writer.write(record["cps"] - 1, _BITS_CPS)
        writer.write(record["offset"], _BITS_OFFSET)
        writer.write(record["ms"] - _MS_FLOOR, _BITS_MS)
    return writer.bytes()


def _unpack_records(body, count):
    reader = _BitReader(body)
    records = []
    for _ in range(count):
        cue_len = reader.read(_BITS_CUE_LEN) + 2
        cue = "".join(_CUE_ALPHABET[reader.read(_BITS_CUE_CHAR)] for _ in range(cue_len))
        lang = _LANG_ORDER[reader.read(_BITS_LANG)]
        chars = reader.read(_BITS_CHARS) + 1
        cps = reader.read(_BITS_CPS) + 1
        offset = reader.read(_BITS_OFFSET)
        ms = reader.read(_BITS_MS) + _MS_FLOOR
        records.append(
            {
                "id": len(records),
                "cue": cue,
                "lang": lang,
                "chars": chars,
                "cps": cps,
                "offset": offset,
                "ms": ms,
            }
        )
    return records


def serialize(index):
    """Write the index out as deterministic compact bytes."""
    records = index["records"]
    header = _MAGIC_BYTES + bytes((_FORMAT_VERSION,)) + struct.pack(">I", len(records))
    return header + _pack_records(records)


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    if not isinstance(data, (bytes, bytearray)):
        raise ValueError("index payload must be bytes")
    if len(data) < 9 or bytes(data[:4]) != _MAGIC_BYTES:
        raise ValueError("unknown index payload")
    version = data[4]
    if version != _FORMAT_VERSION:
        raise ValueError("unsupported index payload version: %r" % version)
    (count,) = struct.unpack(">I", bytes(data[5:9]))
    try:
        records = _unpack_records(bytes(data[9:]), count)
    except (IndexError, KeyError, struct.error) as exc:
        raise ValueError("corrupt index payload") from exc
    return _make_structure(records)
