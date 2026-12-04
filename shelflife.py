"""Shelf-life engine: Q10 decay model driven by temperature history.

L(T) = L_ref * Q10^((T_ref - T)/10)     Round 1 proposal, section 3
D   += dt / L(T) * chill(T)            damage accumulates; lost at D >= 1
chill(T) = 1.0 above the crop's chilling threshold, else the v2 multiplier
remaining life = (1 - D) * L(T_now)     loss rate = 1 / L(T)

The chilling term is behind ``life.chilling.enabled``: flag off is the v1 model,
flag on (v2) is the proposal's chilling-injury root cause made explicit. Its
thresholds and multiplier are ASSUMPTIONs in config.yaml.

Every batch is tracked, never an individual worker.
"""

from __future__ import annotations

from crops import Crop


def life_h(
    crop: Crop, temp_c: float, life_scale: float, q10: float | None = None
) -> float:
    """Remaining life at constant temperature ``temp_c`` (hours).

    ``q10`` overrides the crop value for the uncertainty range and the Q10
    sensitivity panel; the base call uses the crop's own Q10.
    """
    exponent = (crop.ref_temp_c - float(temp_c)) / 10.0
    factor = crop.q10 if q10 is None else float(q10)
    if factor <= 0:
        raise ValueError("Q10 must be positive")
    return max(1e-9, crop.ref_life_h * life_scale * (factor**exponent))


def loss_rate_per_h(crop: Crop, temp_c: float, life_scale: float) -> float:
    """1 / L(T): how fast damage grows at this temperature."""
    return 1.0 / life_h(crop, temp_c, life_scale)


def damage_increment(crop: Crop, temp_c: float, dt_h: float, life_scale: float) -> float:
    """Damage added over ``dt_h`` hours at ``temp_c`` (Q10 term only, v1)."""
    return float(dt_h) / life_h(crop, temp_c, life_scale)


def chilling_damage_factor(crop: Crop, temp_c: float, config) -> float:
    """v2 chilling-injury multiplier: 1.0 at or above the crop threshold.

    The Q10 term alone always rewards colder storage, which is wrong for a
    chilling-sensitive crop. Below ``crops.<name>.chill_max_c`` the damage rate
    is multiplied by ``life.chilling.multiplier`` (ASSUMPTION). The whole term
    sits behind ``life.chilling.enabled`` so v1 (flag off) and v2 (flag on) can
    both be reported from the same engine.
    """
    if not bool(config.get("life.chilling.enabled")):
        return 1.0
    threshold = float(config.get(f"crops.{crop.name}.chill_max_c"))
    if float(temp_c) >= threshold:
        return 1.0
    return float(config.get("life.chilling.multiplier"))


def initial_damage(ripeness: int, ripeness_damage: list[float]) -> float:
    """Advanced ripeness starts with part of its life already spent (ASSUMPTION)."""
    if ripeness < 1 or ripeness > len(ripeness_damage):
        raise ValueError(f"ripeness must be 1..{len(ripeness_damage)}, got {ripeness}")
    return float(ripeness_damage[ripeness - 1])


def remaining_life_h(
    damage: float,
    crop: Crop,
    temp_c: float,
    life_scale: float,
    q10: float | None = None,
) -> float:
    """Expected hours left for a batch with this damage at this temperature."""
    return max(0.0, (1.0 - float(damage)) * life_h(crop, temp_c, life_scale, q10))


def remaining_life_fraction(damage: float) -> float:
    """Share of life left, independent of the crop (used for ordering and risk)."""
    return max(0.0, 1.0 - float(damage))


def is_lost(damage: float) -> bool:
    return float(damage) >= 1.0
