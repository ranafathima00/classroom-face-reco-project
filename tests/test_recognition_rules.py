"""Tests for the face-recognition decision rules.

These are fast, camera-free tests. They cover the exact rules used by
``recognition.recognize_frame`` so the live pages and the tests cannot drift
apart:

* a strong match is accepted even when a second student is close
* a weak near-tie is still rejected as ambiguous
* a genuinely poor match stays Unknown
* several detected faces are matched independently
* the same student cannot be assigned to two faces in one frame
"""

import numpy as np

import recognition
from config import (
    LBPH_CONFIDENCE_MAX,
    LBPH_MARGIN,
    LBPH_STRONG_MARGIN,
    LBPH_STRONG_MATCH,
)
from recognition import classify_match, draw_results, resolve_duplicate_faces


def _decide(
    best,
    second=None,
    *,
    threshold=None,
    margin=None,
    strong=None,
    strong_margin=None,
):
    return classify_match(
        best,
        second,
        threshold=LBPH_CONFIDENCE_MAX if threshold is None else threshold,
        margin=LBPH_MARGIN if margin is None else margin,
        strong_match=LBPH_STRONG_MATCH if strong is None else strong,
        strong_margin=(
            LBPH_STRONG_MARGIN if strong_margin is None else strong_margin
        ),
    )


# ---------------------------------------------------------------------------
# classify_match: strong / ambiguous / unknown / clear
# ---------------------------------------------------------------------------
def test_strong_match_is_accepted_even_when_runner_up_is_close():
    # Best is a very strong match; second student is behind but within the
    # normal margin. A small but real gap is enough for a strong match.
    decision = _decide(best=20.0, second=27.0, margin=12.0, strong=50.0, strong_margin=2.0)
    assert decision["known"] is True
    assert decision["ambiguous"] is False
    assert decision["reason"].startswith("accepted (strong")


def test_live_range_strong_match_needs_small_gap():
    # Real live frames often score ~60-68 with a modest gap to runner-up.
    accepted = _decide(best=63.0, second=71.0, strong=70.0, strong_margin=6.0)
    assert accepted["known"] is True
    assert accepted["ambiguous"] is False

    # Same confidence but the runner-up is too close: stay Unknown.
    rejected = _decide(best=63.0, second=66.0, strong=70.0, strong_margin=6.0)
    assert rejected["known"] is False
    assert rejected["ambiguous"] is True


def test_strong_confidence_does_not_bypass_an_exact_tie():
    # Both scores are excellent, but the runner-up is essentially identical.
    # This should stay Unknown rather than guess a name.
    decision = _decide(
        best=49.0, second=49.4, margin=14.0, strong=50.0, strong_margin=2.0
    )
    assert decision["known"] is False
    assert decision["ambiguous"] is True


def test_weak_near_tie_is_rejected_as_ambiguous():
    # Not a strong match (above 50) and the runner-up is within the margin.
    decision = _decide(best=65.0, second=70.0, margin=12.0, strong=50.0)
    assert decision["known"] is False
    assert decision["ambiguous"] is True
    assert "ambiguous" in decision["reason"]


def test_poor_confidence_stays_unknown():
    # Worse than the threshold, even though it would otherwise beat the margin.
    decision = _decide(best=95.0, second=140.0, threshold=90.0)
    assert decision["known"] is False
    assert decision["ambiguous"] is False
    assert "threshold" in decision["reason"]


def test_clear_match_is_accepted():
    decision = _decide(best=60.0, second=90.0, margin=12.0, strong=50.0)
    assert decision["known"] is True
    assert decision["ambiguous"] is False


def test_single_student_has_no_ambiguity():
    # second_confidence is None when only one student is enrolled.
    decision = _decide(best=70.0, second=None)
    assert decision["known"] is True


# ---------------------------------------------------------------------------
# resolve_duplicate_faces
# ---------------------------------------------------------------------------
def _match(student_id, name, confidence, known=True):
    return {
        "known": known,
        "student_id": student_id,
        "name": name,
        "label": name,
        "roll_number": name,
        "class_name": "C",
        "confidence": confidence,
        "ambiguous": False,
        "reason": "accepted",
        "explanation": "",
        "bbox": (0, 0, 1, 1),
    }


def test_duplicate_student_keeps_the_more_confident_face():
    matches = [
        _match(9, "rana", 40.0),
        _match(9, "rana", 18.0),  # better (lower) confidence -> should win
        _match(10, "riza", 22.0),
    ]
    resolved = resolve_duplicate_faces(matches)
    assert resolved[0]["known"] is False, "weaker duplicate must be demoted"
    assert resolved[1]["known"] is True
    assert resolved[2]["known"] is True
    assert "duplicate" in resolved[0]["reason"]


def test_duplicate_resolution_leaves_unique_students_alone():
    matches = [_match(9, "rana", 30.0), _match(10, "riza", 25.0)]
    resolved = resolve_duplicate_faces(matches)
    assert all(m["known"] for m in resolved)


# ---------------------------------------------------------------------------
# recognize_frame: independent faces + unknown + duplicates (monkeypatched)
# ---------------------------------------------------------------------------
class _FakeModel:
    def __init__(self, mapping):
        self.mapping = mapping

    def predict(self, crop):
        return self.mapping[crop]


class _FakeDetector:
    def __init__(self, faces):
        self.faces = faces

    def detect_faces(self, _frame):
        return self.faces


_LABELS = {
    "9": {"id": 9, "name": "rana", "roll_number": "R1", "class_name": "CSE"},
    "10": {"id": 10, "name": "riza", "roll_number": "R2", "class_name": "BT"},
}


def _run_frame(monkeypatch, faces, mapping):
    monkeypatch.setattr(recognition, "_prepare_gray", lambda img: img)
    monkeypatch.setattr(
        recognition, "_load_model_and_meta", lambda: (_FakeModel(mapping), {"labels": _LABELS})
    )
    monkeypatch.setattr(recognition, "_load_student_models", lambda: {})
    monkeypatch.setattr(recognition, "get_detector", lambda: _FakeDetector(faces))
    return recognition.recognize_frame("frame")


def test_recognize_frame_matches_each_face_independently(monkeypatch):
    faces = [("faceA", (0, 0, 10, 10)), ("faceB", (20, 20, 30, 30))]
    mapping = {"faceA": (9, 20.0), "faceB": (10, 25.0)}

    results = _run_frame(monkeypatch, faces, mapping)

    assert [r["name"] for r in results] == ["rana", "riza"]
    assert all(r["known"] for r in results)


def test_recognize_frame_keeps_unknown_face_unknown(monkeypatch):
    faces = [("faceA", (0, 0, 10, 10)), ("stranger", (20, 20, 30, 30))]
    # "99" is not a registered label -> must stay Unknown.
    mapping = {"faceA": (9, 20.0), "stranger": (99, 30.0)}

    results = _run_frame(monkeypatch, faces, mapping)

    stranger = [r for r in results if r["name"] == "Unknown"]
    assert len(stranger) == 1
    assert stranger[0]["known"] is False


def test_recognize_frame_prevents_duplicate_student_assignment(monkeypatch):
    # Two faces resolve to the same student; only the better one stays known.
    faces = [("weak", (0, 0, 10, 10)), ("strong", (20, 20, 30, 30))]
    mapping = {"weak": (9, 35.0), "strong": (9, 15.0)}

    results = _run_frame(monkeypatch, faces, mapping)

    known = [r for r in results if r["known"]]
    assert len(known) == 1, "only one face may keep the student"
    assert known[0]["confidence"] == 15.0
    assert any("duplicate" in r["reason"] for r in results)


# ---------------------------------------------------------------------------
# draw_results: the live page hides Unknown faces
# ---------------------------------------------------------------------------
def _draw_result(known, bbox):
    return {
        "known": known,
        "bbox": bbox,
        "label": "rana" if known else "Unknown",
        "confidence": 20.0 if known else 95.0,
        "ambiguous": False,
    }


def test_draw_results_can_hide_unknown_faces():
    frame = np.zeros((60, 60, 3), dtype=np.uint8)
    results = [
        _draw_result(True, (2, 2, 20, 20)),
        _draw_result(False, (35, 35, 55, 55)),
    ]

    hidden = draw_results(frame, results, show_unknown=False)

    # The hidden Unknown box must leave its region untouched.
    assert np.array_equal(hidden[35:56, 35:56], frame[35:56, 35:56])
    # The recognized student is still drawn (the region changed).
    assert not np.array_equal(hidden[2:21, 2:21], frame[2:21, 2:21])


def test_draw_results_shows_unknown_by_default():
    frame = np.zeros((60, 60, 3), dtype=np.uint8)
    results = [_draw_result(False, (10, 10, 30, 30))]

    drawn = draw_results(frame, results)

    assert not np.array_equal(drawn[10:31, 10:31], frame[10:31, 10:31])
