"""Intake for raw manifest lines.

A manifest line is six ``|`` separated segments::

    cue|lang|chars|cps|offset_ms|duration_ms

The gate is strict on purpose: every rule here mirrors the independent
ground-truth reader used by the measurement script, so a line that the gate
accepts is exactly a line the reference batch reader accepts.  Rejected lines
never reach a record, never occupy a filing slot and never shift later ids:
ids are assigned to accepted records in acceptance order by the wiring layer.

Accounting is lean: one abstract unit per raw line examined (split plus the
whole validation pass is one touch of the line).
"""

from __future__ import annotations

import re

from . import Meter

LANGS = ('en', 'ja', 'fr', 'de', 'es')
_LANG_SET = frozenset(LANGS)

# The cue grammar and the digit grammar are the same expressions the
# independent reference reader uses; the trailing ``\Z`` makes the match
# whole-string without accepting a trailing newline.
_CUE_RE = re.compile(r"[a-z][a-z0-9_]{1,15}\Z")
_DIGITS_RE = re.compile(r"[0-9]{1,7}\Z")

# Range contracts for the numeric segments.
CHARS_MIN, CHARS_MAX = 1, 120
CPS_MIN, CPS_MAX = 1, 60
OFFSET_MIN, OFFSET_MAX = 0, 600000
MS_MIN, MS_MAX = 200, 3600000


def clean_lang(kind):
    """Normalise a kind spelling for storage and display."""
    return kind.strip().lower()


def _bump(reasons, code):
    reasons[code] = reasons.get(code, 0) + 1


def parse_lines(lines, meter=None):
    """Split and validate raw lines into records.

    Returns ``(records, reasons)``.  ``reasons`` maps a short rejection code
    to the number of lines dropped for it; each rejected line contributes to
    exactly one code.  Record ids are local to this call and restart at zero;
    the pipeline re-numbers the whole accepted stream afterwards.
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

        cue, lang_text, chars_text, cps_text, offset_text, ms_text = parts

        if not _CUE_RE.match(cue):
            _bump(reasons, "bad_cue")
            continue

        lang = lang_text.lower()
        if lang not in _LANG_SET:
            _bump(reasons, "bad_lang")
            continue

        if not (
            _DIGITS_RE.match(chars_text)
            and _DIGITS_RE.match(cps_text)
            and _DIGITS_RE.match(offset_text)
            and _DIGITS_RE.match(ms_text)
        ):
            _bump(reasons, "bad_number")
            continue

        chars = int(chars_text)
        cps = int(cps_text)
        offset = int(offset_text)
        ms = int(ms_text)

        if not (
            CHARS_MIN <= chars <= CHARS_MAX
            and CPS_MIN <= cps <= CPS_MAX
            and OFFSET_MIN <= offset <= OFFSET_MAX
            and MS_MIN <= ms <= MS_MAX
        ):
            _bump(reasons, "bad_range")
            continue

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
    return records, reasons
