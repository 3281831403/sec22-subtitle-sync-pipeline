"""Run summary.

The summary is the only thing most operators look at, so it stays small and
flat: counters plus the busiest kinds.  It is rendered as JSON text with the
same layout used by hand-over tickets.  The report is fully deterministic --
it carries no wall clock -- so rendering it twice for the same state yields
byte-identical text and ``json.loads(text)`` equals :func:`build`.
"""

from __future__ import annotations

import json

from . import __version__


def build(state):
    """Collect the counters for a run."""
    stats = state["stats"]

    per_kind = {}
    for record in state["records"]:
        name = record["lang"]
        per_kind[name] = per_kind.get(name, 0) + 1
    # Busiest kinds: count first (descending), name as the stable tie break.
    top_langs = sorted(per_kind.items(), key=lambda item: (-item[1], item[0]))[:3]

    accepted = int(stats.get("accepted", 0))
    rejected = int(stats.get("rejected", 0))
    cache_stats = state["cache"].stats()
    return {
        "cues": accepted,
        "rejected": rejected,
        "reject_reasons": dict(stats.get("reject_reasons", {})),
        "total": accepted + rejected,
        "tracked": len(state["records"]),
        "requests": int(stats.get("requests", 0)),
        "emitted": int(stats.get("emitted", 0)),
        "cache_hits": int(cache_stats["hits"]),
        "cache_misses": int(cache_stats["misses"]),
        "top_langs": [[name, count] for name, count in top_langs],
        "version": __version__,
    }


def render(report):
    """Render a summary as deterministic JSON text."""
    return json.dumps(report, indent=1)
