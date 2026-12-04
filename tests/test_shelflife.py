"""Gate G2: the Q10 engine, checked against hand calculations."""

from __future__ import annotations

import pytest

import shelflife


def test_life_matches_hand_calculation(crop_table):
    banana = crop_table["banana"]
    # 240 h at 14 C; Q10 = 2 means 10 C warmer halves the life
    assert shelflife.life_h(banana, 14.0, 1.0) == pytest.approx(240.0)
    assert shelflife.life_h(banana, 24.0, 1.0) == pytest.approx(120.0)
    assert shelflife.life_h(banana, 4.0, 1.0) == pytest.approx(480.0)


def test_constant_temperature_batch_is_lost_at_hand_calculated_time(crop_table):
    for name in ("banana", "papaya", "tomato", "okra"):
        crop = crop_table[name]
        assert shelflife.life_h(crop, crop.ref_temp_c, 1.0) == pytest.approx(
            crop.ref_life_h
        )
        damage = shelflife.initial_damage(1, [0.0, 0.2, 0.4])
        hours = 0.0
        step = 0.25
        while damage < 1.0 and hours < 4.0 * crop.ref_life_h:
            damage += shelflife.damage_increment(crop, crop.ref_temp_c, step, 1.0)
            hours += step
        assert hours == pytest.approx(crop.ref_life_h, abs=step)


def test_warmer_means_faster_loss(crop_table):
    tomato = crop_table["tomato"]
    assert shelflife.life_h(tomato, 16.0, 1.0) < shelflife.life_h(tomato, 10.0, 1.0)
    assert shelflife.loss_rate_per_h(tomato, 16.0, 1.0) > shelflife.loss_rate_per_h(
        tomato, 10.0, 1.0
    )


def test_remaining_life_and_ripeness(crop_table):
    okra = crop_table["okra"]
    damage = shelflife.initial_damage(2, [0.0, 0.2, 0.4])
    assert damage == pytest.approx(0.2)
    assert shelflife.remaining_life_h(damage, okra, 9.0, 1.0) == pytest.approx(
        0.8 * 144.0
    )
    assert shelflife.remaining_life_fraction(damage) == pytest.approx(0.8)
    assert shelflife.initial_damage(3, [0.0, 0.2, 0.4]) == pytest.approx(0.4)


def test_is_lost():
    assert not shelflife.is_lost(0.999)
    assert shelflife.is_lost(1.0)


def test_life_scale_scales_life(crop_table):
    papaya = crop_table["papaya"]
    assert shelflife.life_h(papaya, 12.0, 2.0) == pytest.approx(2.0 * papaya.ref_life_h)


def _chilling_config(config, enabled: bool):
    import copy

    from params import Config

    raw = copy.deepcopy(config.raw)
    raw["life"]["chilling"]["enabled"] = {
        "value": enabled,
        "unit": "flag",
        "tag": "ASSUMPTION",
        "note": "test flag",
    }
    return Config(
        raw=raw,
        registry=config.registry,
        source_path=config.source_path,
        config_hash=config.config_hash,
    )


def test_chilling_factor_is_one_when_the_flag_is_off(config, crop_table):
    off = _chilling_config(config, False)
    assert shelflife.chilling_damage_factor(crop_table["tomato"], 4.0, off) == 1.0


def test_chilling_multiplier_applies_below_the_threshold_only(config, crop_table):
    on = _chilling_config(config, True)
    tomato = crop_table["tomato"]
    threshold = float(on.get("crops.tomato.chill_max_c"))
    multiplier = float(on.get("life.chilling.multiplier"))
    assert shelflife.chilling_damage_factor(tomato, threshold - 0.1, on) == pytest.approx(
        multiplier
    )
    assert shelflife.chilling_damage_factor(tomato, threshold + 0.1, on) == 1.0
    below = shelflife.damage_increment(tomato, threshold - 0.5, 1.0, 1.0)
    above = shelflife.damage_increment(tomato, threshold + 0.5, 1.0, 1.0)
    assert below * multiplier > above


def test_ripeness_bounds(crop_table):
    with pytest.raises(ValueError):
        shelflife.initial_damage(0, [0.0, 0.2, 0.4])
    with pytest.raises(ValueError):
        shelflife.initial_damage(4, [0.0, 0.2, 0.4])
