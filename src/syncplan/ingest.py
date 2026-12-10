"""Intake for raw manifest lines.

A line is accepted only when every one of the six documented segments is
present and in range.  Rejection is cheap and total: nothing is repaired, ids
are assigned in acceptance order, and the reason for each drop is counted so
the summary and the file stay in step.

Accounting: one unit per manifest line, whether it is kept or dropped.  Filing
the kept items is charged by :mod:`syncplan.index`.
"""

from __future__ import annotations

import re

from . import Meter

LANGS = ('en', 'ja', 'fr', 'de', 'es')

_CUE = re.compile(r"[a-z][a-z0-9_]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")

# inclusive bounds for each numeric manifest field
BOUNDS = {
    "chars": (1, 120),
    "cps": (1, 60),
    "offset": (0, 600000),
    "ms": (200, 3600000),
}


def clean_lang(kind):
    """Normalise a language spelling; unknown names keep the spelling."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_lines(lines, meter=None):
    """Split raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short code to the number
    of lines dropped for it; ids are assigned in acceptance order starting at 0.
    """
    meter = meter if meter is not None else Meter()
    records = []
    reasons = {}
    for line in lines:
        meter.charge(1)
        parts = line.strip().split("|")
        if len(parts) != 6:
            _bump(reasons, "bad_fields")
            continue
        cue, lang, chars_text, cps_text, offset_text, ms_text = parts
        if not _CUE.match(cue):
            _bump(reasons, "bad_cue")
            continue
        lang = clean_lang(lang)
        if lang not in LANGS:
            _bump(reasons, "bad_lang")
            continue
        values = {}
        reason = None
        for key, text in (
            ("chars", chars_text),
            ("cps", cps_text),
            ("offset", offset_text),
            ("ms", ms_text),
        ):
            if not _DIGITS.match(text):
                reason = "bad_" + key
                break
            value = int(text)
            low, high = BOUNDS[key]
            if value < low or value > high:
                reason = "bad_" + key
                break
            values[key] = value
        if reason is not None:
            _bump(reasons, reason)
            continue
        records.append(
            {
                "id": len(records),
                "cue": cue,
                "lang": lang,
                "chars": values["chars"],
                "cps": values["cps"],
                "offset": values["offset"],
                "ms": values["ms"],
            }
        )
    return records, reasons
