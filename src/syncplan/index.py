"""Filing and scoring for cues.

Every accepted item is filed under each target track it can feed, so a request
can walk a short list instead of the whole table.  Each per-track list is kept
best first, which lets a request stop as soon as it has enough hits.

The score is an estimate of how well an item survives a target: drift consumes
the most, cue length and reading speed the rest.  A target whose ceilings the
item exceeds cannot carry it at all, so the item is not filed there.

Serialisation writes the whole table as one compact, deterministic payload:
the same records always produce the same bytes, and reading it back rewrites
exactly the same payload.

Accounting: one unit per accepted item filed.
"""

from __future__ import annotations

import struct

from . import Meter
from .ingest import LANGS

TRACKS = (
    {"name": "t_srt", "chars": 42, "cps": 20, "offset": 2000},
    {"name": "t_ja", "chars": 32, "cps": 15, "offset": 4000},
    {"name": "t_wide", "chars": 84, "cps": 25, "offset": 8000},
    {"name": "t_open", "chars": 120, "cps": 40, "offset": 30000},
)

TRACK_BY_NAME = {tgt["name"]: tgt for tgt in TRACKS}

SCORE_MAX = 1000

_MAGIC = b"SB1"

_CHAR_ORDER = "abcdefghijklmnopqrstuvwxyz0123456789_"
_CHAR_BITS = {char: value for value, char in enumerate(_CHAR_ORDER)}
_CHARS = tuple(_CHAR_ORDER)
_LANG_BITS = {name: value for value, name in enumerate(LANGS)}

# bits used by one record in the serialized payload
_CUE_LEN_BITS = 4


def _base_score(record):
    """The score of one item, independent of any target."""
    score = (
        SCORE_MAX
        - record["offset"] // 25
        - record["chars"] // 2
        - record["cps"] * 3
    )
    if score < 0:
        return 0
    if score > SCORE_MAX:
        return SCORE_MAX
    return int(score)


def score_of(record, tgt):
    """Predicted score for one item at one target.

    The score does not depend on the target: the target decides whether the
    item fits at all, and :func:`feeds` answers that.
    """
    return _base_score(record)


def feeds(record, tgt):
    """True when the item can be handled at all."""
    return (
        record["chars"] <= tgt["chars"]
        and record["cps"] <= tgt["cps"]
        and record["offset"] <= tgt["offset"]
    )


def _structure(records, postings):
    return {
        "records": list(records),
        "tracks": [dict(tgt) for tgt in TRACKS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def _file(records, meter):
    """File records under every target they feed, best first.

    ``postings`` holds record positions, so the record table is walked once and
    the per-track lists stay a subsequence of one global ordering.
    """
    order = sorted(
        range(len(records)),
        key=lambda position: (-_base_score(records[position]), records[position]["cue"]),
    )
    postings = {tgt["name"]: [] for tgt in TRACKS}
    for position in order:
        record = records[position]
        meter.charge(1)
        for tgt in TRACKS:
            if feeds(record, tgt):
                postings[tgt["name"]].append(position)
    return _structure(records, postings)


def build(records, meter=None):
    """File every item under every target it feeds; one unit per item."""
    meter = meter if meter is not None else Meter()
    return _file(records, meter)


class _BitWriter:
    __slots__ = ("_acc", "_bits", "_out")

    def __init__(self):
        self._acc = 0
        self._bits = 0
        self._out = bytearray()

    def write(self, value, width):
        self._acc = (self._acc << width) | value
        self._bits += width
        while self._bits >= 8:
            self._bits -= 8
            self._out.append((self._acc >> self._bits) & 0xFF)
        self._acc &= (1 << self._bits) - 1

    def finish(self):
        if self._bits:
            self._out.append((self._acc << (8 - self._bits)) & 0xFF)
        return bytes(self._out)


class _BitReader:
    __slots__ = ("_data", "_position", "_acc", "_bits")

    def __init__(self, data):
        self._data = data
        self._position = 0
        self._acc = 0
        self._bits = 0

    def read(self, width):
        while self._bits < width:
            if self._position >= len(self._data):
                raise ValueError("truncated index payload")
            self._acc = (self._acc << 8) | self._data[self._position]
            self._position += 1
            self._bits += 8
        self._bits -= width
        value = (self._acc >> self._bits) & ((1 << width) - 1)
        self._acc &= (1 << self._bits) - 1
        return value


def serialize(index):
    """Write the index out as bytes; the same table always yields the same bytes."""
    writer = _BitWriter()
    records = index["records"]
    for record in records:
        cue = record["cue"]
        writer.write(_LANG_BITS[record["lang"]], 3)
        writer.write(record["chars"], 7)
        writer.write(record["cps"], 6)
        writer.write(record["offset"], 20)
        writer.write(record["ms"], 22)
        writer.write(len(cue) - 2, _CUE_LEN_BITS)
        for char in cue:
            writer.write(_CHAR_BITS[char], 6)
    return _MAGIC + struct.pack(">I", len(records)) + writer.finish()


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    data = bytes(data)
    if len(data) < 7 or data[:3] != _MAGIC:
        raise ValueError("unknown index payload")
    count = struct.unpack(">I", data[3:7])[0]
    reader = _BitReader(data[7:])
    records = []
    for position in range(count):
        lang = LANGS[reader.read(3)]
        chars = reader.read(7)
        cps = reader.read(6)
        offset = reader.read(20)
        ms = reader.read(22)
        cue_len = reader.read(_CUE_LEN_BITS) + 2
        cue = "".join(_CHARS[reader.read(6)] for _ in range(cue_len))
        records.append(
            {
                "id": position,
                "cue": cue,
                "lang": lang,
                "chars": chars,
                "cps": cps,
                "offset": offset,
                "ms": ms,
            }
        )
    return _file(records, Meter())
