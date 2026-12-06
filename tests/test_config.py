"""Gate G1: every config value must be tagged, and the loader must fail loudly."""

from __future__ import annotations

import pytest

from params import VALID_TAGS, ConfigError, load_config, registry_rows


def _write(tmp_path, text):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_real_config_loads_with_every_value_tagged():
    config = load_config()
    assert config.registry, "config must hold tagged parameters"
    for param in config.registry:
        assert param.tag in VALID_TAGS
        assert param.unit
        if param.tag == "SOURCE":
            assert param.ref and param.ref.strip()
        elif param.tag == "ASSUMPTION":
            assert param.note and param.note.strip()
        else:  # ESTIMATE: the method and its inputs must be named
            assert param.ref and param.ref.strip()


def test_assumptions_are_listed_first():
    rows = registry_rows(load_config())
    tags = [row["tag"] for row in rows]
    first_assumption = tags.index("ASSUMPTION")
    assert all(tag == "ASSUMPTION" for tag in tags[:first_assumption])


def test_rejects_missing_tag(tmp_path):
    path = _write(tmp_path, "sim:\n  tick_h: {value: 0.25, unit: h}\n")
    with pytest.raises(ConfigError, match="untagged"):
        load_config(path)


def test_rejects_source_without_reference(tmp_path):
    path = _write(tmp_path, "sim:\n  tick_h: {value: 0.25, unit: h, tag: SOURCE}\n")
    with pytest.raises(ConfigError, match="ref"):
        load_config(path)


def test_rejects_assumption_without_note(tmp_path):
    path = _write(
        tmp_path,
        "sim:\n  tick_h: {value: 0.25, unit: h, tag: ASSUMPTION, note: ' '}\n",
    )
    with pytest.raises(ConfigError, match="note"):
        load_config(path)


def test_rejects_untagged_bare_scalar(tmp_path):
    path = _write(tmp_path, "sim:\n  tick_h: 0.25\n")
    with pytest.raises(ConfigError, match="untagged"):
        load_config(path)


def test_rejects_unknown_tag(tmp_path):
    path = _write(tmp_path, "sim:\n  tick_h: {value: 0.25, unit: h, tag: GUESS}\n")
    with pytest.raises(ConfigError, match="untagged"):
        load_config(path)


def test_v3_overlay_specific_heats_match_the_base_registry():
    """The overlay repeats the four c_p values; a divergence is a silent bug."""
    base = load_config()
    v3 = load_config(v3=True)
    for crop in ("banana", "papaya", "tomato", "okra"):
        path = f"v3.product_thermal_mass.{crop}_cp"
        assert v3.get(path) == base.get(path), path
        assert v3.get(path) > 0


def test_rejects_missing_unit(tmp_path):
    path = _write(tmp_path, "sim:\n  tick_h: {value: 0.25, tag: SOURCE, ref: 'x'}\n")
    with pytest.raises(ConfigError, match="unit"):
        load_config(path)
