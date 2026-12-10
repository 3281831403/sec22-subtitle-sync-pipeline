"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest kinds.  It is rendered with a readable layout
because it is pasted into hand-over tickets.

Every field is derived from the state alone, so two runs over the same batch
render byte for byte the same text and no wall clock reading can make them
disagree.  ``cues`` is read back from the filed records and ``tracked`` from the
index, which keeps the summary's view of the file identical to the payload's.
"""

from __future__ import annotations

import json

VERSION = "1"


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]
    records = state["records"]

    per_kind = {}
    for record in records:
        name = record["lang"]
        per_kind[name] = per_kind.get(name, 0) + 1
    ranked = sorted(per_kind.items(), key=lambda pair: (-pair[1], pair[0]))
    busiest = [[name, count] for name, count in ranked[:3]]

    accepted = len(records)
    rejected = int(stats.get("rejected", 0))
    cache_stats = state["cache"].stats()
    return {
        "cues": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "tracked": int(state["index"]["indexed"]),
        "requests": int(stats.get("requests", 0)),
        "emitted": int(stats.get("emitted", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_langs": busiest,
        "version": VERSION,
    }


def render(report):
    """Render a summary as text."""
    return json.dumps(report, indent=1)
