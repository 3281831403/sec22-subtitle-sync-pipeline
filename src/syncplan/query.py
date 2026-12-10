"""Request validation and result assembly.

Validation is strict: a request must be a mapping with exactly the three
documented fields, a known target, an integer score floor inside the score
range and an integer limit inside the accepted limit range.  Booleans are not
counted as integers, so ``True`` cannot stand in for ``1``.  A rejected
request never touches the index, the store or the counters.

Assembly walks the target's file, which is kept best first, applies the score
floor and stops at the limit.  The result is copied on the way out so no caller
can mutate a stored answer.

Accounting: one unit per assembled answer plus one unit per assembled hit.  A
cached answer examines no items and is free, so repeating a request adds
nothing to the count.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("track", "min_score", "limit")


def validate(spec):
    """Return ``(ok, reason)`` for a request."""
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if set(spec) != set(_FIELDS):
        return False, "bad_keys"
    if not isinstance(spec["track"], str) or spec["track"] not in index_mod.TRACK_BY_NAME:
        return False, "bad_target"
    floor = spec["min_score"]
    if isinstance(floor, bool) or not isinstance(floor, int):
        return False, "bad_floor"
    if floor < 0 or floor > SCORE_MAX:
        return False, "bad_floor"
    limit = spec["limit"]
    if isinstance(limit, bool) or not isinstance(limit, int):
        return False, "bad_limit"
    if limit < 1 or limit > LIMIT_MAX:
        return False, "bad_limit"
    return True, ""


def _hit(record, name, score):
    return {
        "id": record["cue"],
        "track": name,
        "quality": score,
        "chars": record["chars"],
    }


def run(index, cache, spec, meter=None):
    """Assemble the hits for one request.

    An invalid request yields an empty list; callers that must tell the two
    apart check :func:`validate` first, as :func:`syncplan.pipeline.plan` does.
    """
    meter = meter if meter is not None else Meter()
    ok, _reason = validate(spec)
    if not ok:
        return []

    name = spec["track"]
    limit = spec["limit"]
    floor = spec["min_score"]
    tgt = index_mod.TRACK_BY_NAME[name]

    hits = cache.get(spec)
    if hits is None:
        meter.charge(1)
        records = index["records"]
        assembled = []
        for position in index["postings"][name]:
            record = records[position]
            score = index_mod.score_of(record, tgt)
            if score < floor:
                break
            assembled.append(_hit(record, name, score))
            if len(assembled) >= limit:
                break
        hits = assembled
        meter.charge(len(hits))
        cache.put(spec, hits)

    trimmed = hits[:limit]
    return [dict(hit) for hit in trimmed]
