"""Crop table: exactly four crops, loaded from the tagged config registry.

croptable values are starting values labelled ASSUMPTION in config.yaml and must be
checked against the proposal references [6], [7], [8] and [21] before field use.
"""

from __future__ import annotations

from dataclasses import dataclass

from params import Config, ConfigError

CROP_NAMES: tuple[str, ...] = ("banana", "papaya", "tomato", "okra")

ETHYLENE_CLASSES = ("low", "medium", "high")


@dataclass(frozen=True)
class Crop:
    """One crop: safe band, ethylene behaviour, Q10 and reference life."""

    name: str
    safe_min_c: float
    safe_max_c: float
    ethylene_producer: str
    ethylene_sensitive: str
    q10: float
    ref_life_h: float
    ref_temp_c: float

    @property
    def band(self) -> tuple[float, float]:
        return (self.safe_min_c, self.safe_max_c)

    @property
    def band_width_c(self) -> float:
        return self.safe_max_c - self.safe_min_c


def load_crops(config: Config) -> dict[str, Crop]:
    """Build the crop table from config.yaml; every crop must be present."""
    crops: dict[str, Crop] = {}
    for name in CROP_NAMES:
        base = f"crops.{name}"
        producer = str(config.get(f"{base}.ethylene_producer")).lower()
        sensitive = str(config.get(f"{base}.ethylene_sensitive")).lower()
        for value, field_name in ((producer, "ethylene_producer"), (sensitive, "ethylene_sensitive")):
            if value not in ETHYLENE_CLASSES:
                raise ConfigError(
                    f"{base}.{field_name} = {value!r}; expected one of {ETHYLENE_CLASSES}"
                )
        crop = Crop(
            name=name,
            safe_min_c=float(config.get(f"{base}.safe_min_c")),
            safe_max_c=float(config.get(f"{base}.safe_max_c")),
            ethylene_producer=producer,
            ethylene_sensitive=sensitive,
            q10=float(config.get(f"{base}.q10")),
            ref_life_h=float(config.get(f"{base}.ref_life_h")),
            ref_temp_c=float(config.get(f"{base}.ref_temp_c")),
        )
        if crop.safe_min_c >= crop.safe_max_c:
            raise ConfigError(f"{base}: safe band must have min < max")
        if crop.ref_life_h <= 0 or crop.q10 <= 0:
            raise ConfigError(f"{base}: ref_life_h and q10 must be positive")
        crops[name] = crop
    missing = [name for name in CROP_NAMES if name not in crops]
    if missing:
        raise ConfigError(f"missing crops: {missing}")
    return crops


def life_scale(config: Config) -> float:
    """The single frozen reference-life calibration knob (gate G3)."""
    scale = float(config.get("life.life_scale"))
    if scale <= 0:
        raise ConfigError("life.life_scale must be positive")
    return scale


def band_overlap(a: Crop | tuple[float, float], b: Crop | tuple[float, float]) -> float:
    """Length in degC of the overlap between two safe bands (0.0 when disjoint)."""
    a_lo, a_hi = a.band if isinstance(a, Crop) else a
    b_lo, b_hi = b.band if isinstance(b, Crop) else b
    return max(0.0, min(a_hi, b_hi) - max(a_lo, b_lo))
