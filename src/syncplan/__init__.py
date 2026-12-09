"""Subtitle cue alignment planning pipeline

A captioning service keeps a few delivery tracks with their own cue length,
reading speed and drift ceilings.  Cues are filed under the tracks that can
carry them, and a request picks the cues with the best alignment score.

Stages talk to each other through plain dicts.  The shapes below are part of the
public contract and must stay stable:

    Record = {"id": int, "cue": str, "lang": str, "chars": int, "cps": int,
              "offset": int, "ms": int}
    Hit    = {"id": str, "track": str, "quality": int, "chars": int}
    Request = {"track": str, "min_score": int, "limit": int}
    State  = see :mod:`syncplan.pipeline`

Target tracks are ``t_srt``, ``t_ja``, ``t_wide`` and ``t_open``; the track
table lives in :mod:`syncplan.index`.

Work is accounted in abstract units.  Every stage charges a unit for each item
it touches (a manifest line, a filed item, a posting entry, an emitted hit).
When a caller supplies a meter the stage charges that one, otherwise it charges
a throw-away meter; that keeps the accounting free of module level state and
reproducible from run to run.
"""

__all__ = ["Meter", "__version__"]

__version__ = "1"


class Meter:
    """Accumulates abstract work units."""

    __slots__ = ("ops",)

    def __init__(self):
        self.ops = 0

    def charge(self, units=1):
        units = int(units)
        if units > 0:
            self.ops += units

    def reset(self):
        self.ops = 0

    def __repr__(self):  # pragma: no cover - debugging aid
        return "Meter(ops=%d)" % self.ops
