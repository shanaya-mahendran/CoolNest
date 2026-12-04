"""Shared pytest fixtures for the CoolNest tests."""

from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from crops import load_crops  # noqa: E402
from model import Slot, State, Zone  # noqa: E402
from params import Config, load_config  # noqa: E402


@pytest.fixture(scope="session")
def config():
    return load_config()


@pytest.fixture(scope="session")
def crop_table(config):
    return load_crops(config)


@pytest.fixture
def short_config(config):
    """A faster copy of the config with an 8-day run (values already tagged)."""
    raw = copy.deepcopy(config.raw)
    raw["sim"]["days"] = {
        "value": 8,
        "unit": "days",
        "tag": "ASSUMPTION",
        "note": "shortened run for tests only",
    }
    return Config(
        raw=raw,
        registry=config.registry,
        source_path=config.source_path,
        config_hash=config.config_hash,
    )


def build_state(config, crop_table, zones, slots, batches=(), orders=()):
    """Build a State with 4-neighbour slot adjacency over the given slots."""
    adjacency = {}
    for slot in slots.values():
        neighbours = set()
        for dr, dc in ((-1, 0), (1, 0), (0, -1), (0, 1)):
            candidate = f"{slot.zone_id}-r{slot.row + dr}c{slot.col + dc}"
            if candidate in slots:
                neighbours.add(candidate)
        adjacency[slot.id] = neighbours
    return State(
        t_h=0.0,
        zones=zones,
        slots=slots,
        batches={batch.id: batch for batch in batches},
        orders=list(orders),
        crops=crop_table,
        life_scale=1.0,
        tariff_case="base",
        config=config,
        adjacency=adjacency,
    )


def make_zone(
    zone_id: str,
    band_min: float,
    band_max: float,
    setpoint: float,
    realised_mean: float | None = None,
) -> Zone:
    return Zone(
        id=zone_id,
        zone_key="test",
        name="test",
        band_min_c=band_min,
        band_max_c=band_max,
        setpoint_c=setpoint,
        hysteresis_c=0.5,
        area_m2=100.0,
        ua_w_per_k=500.0,
        thermal_capacity_j_per_k=14400000.0,
        stage_capacities_w=[8000.0, 8000.0],
        door_openings_per_h=2.0,
        door_heat_j=500000.0,
        product_heat_w=150.0,
        temp_c=setpoint,
        realised_mean_c=realised_mean,
    )


def make_slots(zone_id: str, rows: int, cols: int) -> dict[str, Slot]:
    slots = {}
    for row in range(rows):
        for col in range(cols):
            slot_id = f"{zone_id}-r{row}c{col}"
            slots[slot_id] = Slot(slot_id, zone_id, row, col)
    return slots
