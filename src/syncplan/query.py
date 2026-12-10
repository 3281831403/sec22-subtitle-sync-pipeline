"""Request validation and result assembly.

A request is a plain dict with exactly the three documented fields, all with
their strict types and ranges.  :func:`validate` is the single gate the
planning entry point uses; an invalid request is refused before any index,
cache, meter or summary counter is touched.

For a valid request the index already carries each track's eligible items in
``(-score, cue)`` order.  The score floor is therefore a prefix condition and
the limit trims that prefix: the assembly walks the ranked posting list,
stops at the first score below the floor (scores are non-increasing) and
stops after ``limit`` hits.  This is exactly the independent answer order.

One abstract unit is charged per emitted hit on a cache miss; a cached answer
is handed back without touching the index or the meter.
"""

from __future__ import annotations

from . import Meter
from . import index as index_mod

SCORE_MAX = 1000
LIMIT_MAX = 50

_FIELDS = ("track", "min_score", "limit")
_FIELD_SET = frozenset(_FIELDS)


def validate(spec):
    """Return ``(ok, reason)`` for a request.

    Booleans are rejected as integers (``bool`` is a subclass of ``int``),
    extra keys are rejected, and every value is range checked.
    """
    if not isinstance(spec, dict):
        return False, "bad_spec"
    if frozenset(spec.keys()) != _FIELD_SET:
        return False, "bad_keys"
    name = spec["track"]
    if not isinstance(name, str) or name not in index_mod.TRACK_BY_NAME:
        return False, "bad_target"
    floor = spec["min_score"]
    if type(floor) is not int or not (0 <= floor <= SCORE_MAX):
        return False, "bad_floor"
    limit = spec["limit"]
    if type(limit) is not int or not (1 <= limit <= LIMIT_MAX):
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
    """Assemble the hits for one already-valid request.

    Returns the hit list (possibly empty).  Results are cached under the full
    request key; the returned list is the cached value on a hit and must not
    be mutated by callers.
    """
    meter = meter if meter is not None else Meter()
    name = spec["track"]
    limit = spec["limit"]
    floor = spec["min_score"]

    cached = cache.get(spec)
    if cached is not None:
        return cached

    records = index["records"]
    hits = []
    for rid in index["postings"][name]:
        record = records[rid]
        quality = index_mod.score_of(record)
        if quality < floor:
            # Postings are ordered by non-increasing score, so every later
            # entry is below the floor too.
            break
        hits.append(_hit(record, name, quality))
        if len(hits) >= limit:
            break

    cache.put(spec, hits)
    meter.charge(len(hits))
    return hits
