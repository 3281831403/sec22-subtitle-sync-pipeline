"""End to end wiring.

``build`` turns a batch of manifest lines into the state every later call
works against; ``plan`` answers one request; ``summarize`` and ``text`` expose
the run summary.

The intake is fed one line at a time so a very large batch never has to be
materialised twice, which keeps peak memory flat when the collector replays a
busy hour.  Accepted records are re-numbered in acceptance order, so rejected
lines never leave gaps or shift identifiers.
"""

from __future__ import annotations

from . import Meter
from . import cache as cache_mod
from . import index as index_mod
from . import ingest as ingest_mod
from . import query as query_mod
from . import report as report_mod

DEFAULT_CAPACITY = 8


def build(lines, capacity=DEFAULT_CAPACITY, meter=None):
    """Build the state for a batch of manifest lines.

    The caller supplied ``meter`` (when given) accounts for intake plus index
    construction; the state owns a separate meter for later request work.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        kept, dropped = ingest_mod.parse_lines([line], meter=meter)
        records.extend(kept)
        for code, count in dropped.items():
            reasons[code] = reasons.get(code, 0) + count

    # Number the accepted stream contiguously in acceptance order.  These ids
    # double as positions into ``state["records"]`` and the index postings.
    for position, record in enumerate(records):
        record["id"] = position

    index_obj = index_mod.build(records, meter=meter)
    return {
        "capacity": capacity,
        "records": records,
        "index": index_obj,
        "cache": cache_mod.Cache(capacity),
        "meter": Meter(),
        "stats": {
            "accepted": len(records),
            "rejected": sum(reasons.values()),
            "reject_reasons": reasons,
            "requests": 0,
            "emitted": 0,
        },
    }


def plan(state, spec):
    """Answer one request.

    Returns ``{"ok": True, "hits": [...]}`` for a valid request and
    ``{"ok": False, "error": reason}`` for a malformed one.  A refused
    request touches neither the index path, the cache, the request meter nor
    the summary counters, so accounts and rendered bytes stay unchanged.
    """
    ok, reason = query_mod.validate(spec)
    if not ok:
        return {"ok": False, "error": reason}
    hits = query_mod.run(state["index"], state["cache"], spec, meter=state["meter"])
    state["stats"]["requests"] += 1
    state["stats"]["emitted"] += len(hits)
    return {"ok": True, "hits": hits}


def summarize(state):
    """Return the run summary for a state."""
    return report_mod.build(state)


def text(state):
    """Return the rendered run summary for a state."""
    return report_mod.render(report_mod.build(state))
