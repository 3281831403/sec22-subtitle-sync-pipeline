"""Filing and scoring for cues.

Every accepted item is filed under each target track, so a request can
walk a short list instead of the whole table.  The score is a plain estimate of
how well the item survives the target.

Serialisation writes the whole structure out as JSON with one space of
indentation: easy to inspect by hand, which matters while the table is still
moving.

One unit is charged per item and target placement.
"""

from __future__ import annotations

import json
import time

from . import Meter

TRACKS = (
    {"name": "t_srt", "chars": 42, "cps": 20, "offset": 2000},
    {"name": "t_ja", "chars": 32, "cps": 15, "offset": 4000},
    {"name": "t_wide", "chars": 84, "cps": 25, "offset": 8000},
    {"name": "t_open", "chars": 120, "cps": 40, "offset": 30000},
)

TRACK_BY_NAME = {tgt["name"]: tgt for tgt in TRACKS}


SCORE_MAX = 1000

_MAGIC = "SUB1"


def score_of(record, tgt):
    """Predicted score for one item at one target."""
    return round((1000 - record["offset"] // 25 - record["chars"] // 2), 3)


def feeds(record, tgt):
    """True when the item can be handled at all."""
    return True


def _structure(records, postings):
    return {
        "records": list(records),
        "tracks": [dict(tgt) for tgt in TRACKS],
        "postings": postings,
        "indexed": sum(len(ids) for ids in postings.values()),
    }


def build(records, meter=None):
    """File every item under every target; one unit per placement."""
    meter = meter if meter is not None else Meter()
    postings = {tgt["name"]: [] for tgt in TRACKS}
    for record in records:
        for tgt in TRACKS:
            meter.charge(1)
            postings[tgt["name"]].append(record["id"])
    return _structure(records, postings)


def serialize(index):
    """Write the index out as bytes."""
    payload = {
        "magic": _MAGIC,
        "written_at": round(time.time(), 6),
        "records": index["records"],
        "postings": index["postings"],
    }
    return json.dumps(payload, indent=1).encode("utf-8")


def deserialize(data):
    """Rebuild an index from :func:`serialize` output."""
    payload = json.loads(data.decode("utf-8"))
    if payload.get("magic") != _MAGIC:
        raise ValueError("unknown index payload")
    postings = {name: list(ids) for name, ids in payload["postings"].items()}
    return _structure(payload["records"], postings)
