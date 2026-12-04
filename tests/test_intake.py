"""Tests for the receipt intake: template, validation and engine-backed preview."""

from __future__ import annotations

import pandas as pd
import pytest

import intake
from liveroom import LiveSession


@pytest.fixture(scope="module")
def live_state(config):
    """The room one live tick into scenario B, used as a read-only intake target."""
    session = LiveSession(config, "B", 1, "P4")
    session.step(20)
    return session.state


def test_template_round_trips_through_the_validator(config):
    template = intake.template_frame()
    assert tuple(template.columns) == intake.TEMPLATE_COLUMNS
    receipts, errors = intake.validate_receipts(template, {"banana", "papaya", "tomato", "okra"})
    assert errors == []
    assert len(receipts) == 2


def test_missing_column_rejects_the_file():
    frame = pd.DataFrame([{"batch_id": "R1", "crop": "okra", "kg": 10}])
    receipts, errors = intake.validate_receipts(frame, {"okra"})
    assert receipts.empty
    assert errors and "missing column" in errors[0]


@pytest.mark.parametrize(
    "row, expected",
    [
        ({"crop": "beans", "kg": 10, "ripeness": 1, "hours_since_harvest": 1}, "unknown crop"),
        ({"crop": "okra", "kg": -5, "ripeness": 1, "hours_since_harvest": 1}, "outside 0"),
        ({"crop": "okra", "kg": 10, "ripeness": 4, "hours_since_harvest": 1}, "not 1-3"),
        ({"crop": "okra", "kg": 10, "ripeness": 1, "hours_since_harvest": 300}, "outside 0"),
        ({"crop": "okra", "kg": "many", "ripeness": 1, "hours_since_harvest": 1}, "not a number"),
    ],
)
def test_bad_rows_are_reported_by_line(row, expected):
    frame = pd.DataFrame([{"batch_id": "R1", **row}])
    receipts, errors = intake.validate_receipts(frame, {"okra", "tomato"})
    assert receipts.empty
    assert errors and expected in errors[0]
    assert errors[0].startswith("line 2")


def test_preview_uses_the_engine_slotter_and_never_repeats_a_slot(live_state):
    receipts = pd.DataFrame(
        [
            {
                "batch_id": "T0001",
                "crop": "tomato",
                "kg": 100.0,
                "ripeness": 1,
                "hours_since_harvest": 2.0,
                "supplier": "test",
            },
            {
                "batch_id": "T0002",
                "crop": "tomato",
                "kg": 100.0,
                "ripeness": 1,
                "hours_since_harvest": 2.0,
                "supplier": "test",
            },
        ]
    )
    preview = intake.preview(live_state, "P4", receipts)
    assert len(preview) == 2
    assert (preview["predicted_life_h"] > 0).all()
    slots = list(preview["suggested_slot"])
    assert slots[0] != slots[1], "two receipts must not be offered the same slot"


def test_predicted_life_falls_as_the_room_warms(live_state):
    warm, _damage = intake.predicted_life(live_state, "tomato", 1, 2.0, 13.0)
    cold, _damage = intake.predicted_life(live_state, "tomato", 1, 2.0, 10.0)
    assert cold > warm
