"""Public checks for the sec22-subtitle-sync-pipeline pipeline.

The batch below is generated deterministically so a failure is reproducible.
Nothing here measures a budget; it pins the contract the counted targets are
built on: what a batch reports about itself, what a hit looks like, how the
score floor narrows a result, that the payload round-trips and that the summary
carries the documented fields.
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from syncplan import cache, index, pipeline, query  # noqa: E402

CHAR_BUCKETS = (24, 32, 42, 56, 72, 84, 96, 120)
CPS_BUCKETS = (8, 12, 15, 18, 20, 25, 30, 40)
OFFSETS = (0, 400, 1200, 2000, 4000, 8000, 16000, 30000)
DURATIONS = (800, 1500, 2500, 4000, 6000, 9000)
KINDS = ('en', 'ja', 'fr', 'de', 'es')
CODECS = KINDS
LAYOUTS = KINDS
TIERS = KINDS
LANGS = KINDS

FLOORS = (150, 300, 450, 600)
TIGHT_FLOORS = (0, 100, 200, 300, 400, 500, 600, 700, 800, 900)
LIMITS = (3, 5, 8, 12)

TRACKS = index.TRACKS
TRACK_BY_NAME = index.TRACK_BY_NAME

_CUE = re.compile(r"[a-z][a-z0-9_]{1,15}\Z")
_DIGITS = re.compile(r"[0-9]{1,7}\Z")


def make_lines(seed, n):
    """Deterministic batch of well formed manifest lines."""
    rng = random.Random(seed)
    lines = []
    for position in range(n):
        lang = rng.choice(KINDS)
        if rng.random() < 0.1:
            lang = lang.upper()
        lines.append(
            "c%04d|%s|%d|%d|%d|%d"
            % (
                position + 1,
                lang,
                rng.choice(CHAR_BUCKETS),
                rng.choice(CPS_BUCKETS),
                rng.choice(OFFSETS),
                rng.choice(DURATIONS),
            )
        )
    return lines


def bad_lines():
    """Twenty malformed manifest lines covering the rejection reasons."""
    return ['not-a-manifest-line', 'c0001|en|42|20|2000', 'c0001|en|42|20|2000|4000|extra', '', 'C0001|en|42|20|2000|4000', '0001|en|42|20|2000|4000', 'c|en|42|20|2000|4000', 'c0001|xx|42|20|2000|4000', 'c0001||42|20|2000|4000', 'c0001|en|0|20|2000|4000', 'c0001|en|121|20|2000|4000', 'c0001|en|x|20|2000|4000', 'c0001|en|42|0|2000|4000', 'c0001|en|42|61|2000|4000', 'c0001|en|42|x|2000|4000', 'c0001|en|42|20|600001|4000', 'c0001|en|42|20|x|4000', 'c0001|en|42|20|2000|100', 'c0001|en|42|20|2000|1s', '  ']


def malformed_six():
    """One malformed line per rejection reason."""
    return ['not-a-manifest-line', 'C0002|en|42|20|2000|4000', 'c0002|xx|42|20|2000|4000', 'c0002|en|0|20|2000|4000', 'c0002|en|42|0|2000|4000', 'c0002|en|42|20|600001|4000']


def boundary_lines():
    """Accepted lines sitting exactly on the range boundaries."""
    return ['e001|en|1|1|0|200', 'e002|es|120|60|600000|3600000']


def edge_lines():
    """Duplicate keys and out of range values around the edges."""
    return ['dupcue|en|42|20|2000|4000', 'dupcue|en|42|20|2000|4000', 'dupcue|ja|32|15|0|800', 'edgecue|de|120|40|30000|9000', 'edgecue01|es|0|20|2000|4000', 'edgecue02|es|121|20|2000|4000', 'edgecue03|es|42|61|2000|4000', 'edgecue04|es|42|20|600001|4000']


def batch_with_rejects(seed, total, bad):
    """A batch of ``total`` lines that carries ``bad`` malformed lines."""
    good = make_lines(seed, total - bad)
    half = len(good) // 2
    noisy = bad_lines() * (bad // len(bad_lines()))
    return good[:half] + noisy + good[half:]


def parse_reference(lines):
    """Independent reading of a batch, used as ground truth."""
    clips = []
    for line in lines:
        parts = line.strip().split("|")
        if len(parts) != 6:
            continue
        cue, lang, chars_text, cps_text, offset_text, ms_text = parts
        if not _CUE.match(cue):
            continue
        lang = lang.lower()
        if lang not in ("en", "ja", "fr", "de", "es"):
            continue
        if not _DIGITS.match(chars_text) or not _DIGITS.match(cps_text):
            continue
        if not _DIGITS.match(offset_text) or not _DIGITS.match(ms_text):
            continue
        chars, cps = int(chars_text), int(cps_text)
        offset, ms = int(offset_text), int(ms_text)
        if not (1 <= chars <= 120):
            continue
        if not (1 <= cps <= 60):
            continue
        if not (0 <= offset <= 600000):
            continue
        if not (200 <= ms <= 3600000):
            continue
        clips.append(
            {
                "id": len(clips),
                "cue": cue,
                "lang": lang,
                "chars": chars,
                "cps": cps,
                "offset": offset,
                "ms": ms,
            }
        )
    return clips


def reference_score(clip, tgt):
    """Independent score model, shared with no implementation code."""
    score = (1000 - clip["offset"] // 25 - clip["chars"] // 2
        - clip["cps"] * 3)
    if score < 0:
        return 0
    if score > 1000:
        return 1000
    return int(score)


def reference_hits(clips, spec):
    """Independent answer for one request, used as ground truth."""
    tgt = TRACK_BY_NAME[spec["track"]]
    rows = []
    for clip in clips:
        if not (clip["chars"] <= tgt["chars"] and clip["cps"] <= tgt["cps"]
        and clip["offset"] <= tgt["offset"]):
            continue
        score = reference_score(clip, tgt)
        if score < spec["min_score"]:
            continue
        rows.append((score, clip))
    rows.sort(key=lambda pair: (-pair[0], pair[1]["cue"]))
    return [
        {
            "id": clip["cue"],
            "track": tgt["name"],
            "quality": score,
            "chars": clip["chars"],
        }
        for score, clip in rows[: spec["limit"]]
    ]


def make_requests(seed, n, limit=None):
    """Deterministic requests: target, score floor and limit."""
    rng = random.Random(seed)
    floors = FLOORS if limit is None else TIGHT_FLOORS
    requests = []
    seen = set()
    attempts = 0
    while len(requests) < n:
        attempts += 1
        if attempts > 20000:
            raise ValueError("cannot build %d distinct requests" % n)
        spec = {
            "track": rng.choice([tgt["name"] for tgt in TRACKS]),
            "min_score": rng.choice(floors),
            "limit": limit if limit is not None else rng.choice(LIMITS),
        }
        key = (spec["track"], spec["min_score"], spec["limit"])
        if key in seen:
            continue
        seen.add(key)
        requests.append(spec)
    return requests


def expected_placements(clips):
    """How many item/target placements a correct build files."""
    total = 0
    for clip in clips:
        for tgt in TRACKS:
            if (clip["chars"] <= tgt["chars"] and clip["cps"] <= tgt["cps"]
        and clip["offset"] <= tgt["offset"]):
                total += 1
    return total


def top_kinds(clips, top=3):
    """Busiest kinds, count first and name as the tie breaker."""
    counts = {}
    for clip in clips:
        name = clip["lang"]
        counts[name] = counts.get(name, 0) + 1
    ranked = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))[:top]
    return [[name, count] for name, count in ranked]


def f1(got, want):
    """Identity level F1 between two answer lists."""
    got_ids = {hit["id"] for hit in got}
    want_ids = {hit["id"] for hit in want}
    if not want_ids:
        return 1.0 if not got_ids else 0.0
    if not got_ids:
        return 0.0
    common = len(got_ids & want_ids)
    if not common:
        return 0.0
    precision = common / len(got_ids)
    recall = common / len(want_ids)
    return 2 * precision * recall / (precision + recall)


def ids(hits):
    return [hit["id"] for hit in hits]


def test_batch_counts_clean_and_malformed():
    lines = make_lines(11, 40) + bad_lines()
    state = pipeline.build(lines)
    report = pipeline.summarize(state)
    assert report["cues"] == 40
    assert report["rejected"] == len(bad_lines())
    assert report["total"] == len(lines)
    assert sum(report["reject_reasons"].values()) == len(bad_lines())


def test_request_shape_and_order():
    lines = make_lines(12, 60)
    state = pipeline.build(lines)
    spec = {"track": "t_open", "min_score": 0, "limit": 5}
    answer = pipeline.plan(state, spec)
    assert answer["ok"] is True
    hits = answer["hits"]
    assert isinstance(hits, list) and len(hits) == 5
    for hit in hits:
        assert set(hit) == {"id", "track", "quality", "chars"}
        assert isinstance(hit["id"], str)
        assert hit["track"] == "t_open"
        assert isinstance(hit["quality"], int) and not isinstance(hit["quality"], bool)
        assert isinstance(hit["chars"], int) and not isinstance(hit["chars"], bool)
    order = [(-hit["quality"], hit["id"]) for hit in hits]
    assert order == sorted(order)


def test_score_floor_narrows_result():
    lines = make_lines(13, 80)
    clips = parse_reference(lines)
    state = pipeline.build(lines)
    for spec in (
        {"track": "t_srt", "min_score": 300, "limit": 4},
        {"track": "t_ja", "min_score": 450, "limit": 3},
        {"track": "t_wide", "min_score": 300, "limit": 6},
    ):
        got = ids(pipeline.plan(state, spec)["hits"])
        want = ids(reference_hits(clips, spec))
        assert got == want, spec


def test_serialized_payload_roundtrips():
    lines = make_lines(14, 60) + bad_lines()
    clips = parse_reference(lines)
    state = pipeline.build(lines)
    data = index.serialize(state["index"])
    assert isinstance(data, bytes) and data
    restored = index.deserialize(data)
    assert index.serialize(restored) == data
    for spec in (
        {"track": "t_ja", "min_score": 300, "limit": 4},
        {"track": "t_wide", "min_score": 450, "limit": 2},
    ):
        from_copy = query.run(restored, cache.Cache(8), spec)
        assert ids(from_copy) == ids(reference_hits(clips, spec)), spec


def test_summary_schema_and_rendered_text():
    lines = make_lines(15, 50)
    state = pipeline.build(lines)
    assert pipeline.plan(state, {"track": "t_srt", "min_score": 300, "limit": 3})["ok"] is True
    report = pipeline.summarize(state)
    expected = {
        "cues",
        "rejected",
        "reject_reasons",
        "total",
        "tracked",
        "requests",
        "emitted",
        "cache_hits",
        "cache_misses",
        "top_langs",
        "version",
    }
    assert set(report) == expected
    assert report["version"] == "1"
    assert report["requests"] == 1
    assert report["cues"] == 50
    rendered = pipeline.text(state)
    parsed = json.loads(rendered)
    assert parsed == report
    assert parsed["top_langs"]
    for entry in parsed["top_langs"]:
        assert isinstance(entry, list) and len(entry) == 2
        assert isinstance(entry[0], str) and isinstance(entry[1], int)
