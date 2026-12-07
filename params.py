"""CoolNest configuration loader.

Round 1 proposal, section 1 rule 1: every parameter in config.yaml carries a tag:
``SOURCE`` with a reference, ``ASSUMPTION`` with a note, or ``ESTIMATE`` with the
method and its inputs named (a computed value, neither measured nor assumed). The loader walks the
whole file and raises :class:`ConfigError` on any value that is untagged (or that
claims SOURCE without a reference, or ASSUMPTION without a note). Nothing is
silently defaulted: if it is not in config.yaml with a tag, it is not allowed.
"""

from __future__ import annotations

import copy
import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"
V3_OVERLAY_PATH = Path(__file__).resolve().parent / "config_v3.yaml"
V4_OVERLAY_PATH = Path(__file__).resolve().parent / "config_v4.yaml"

VALID_TAGS = ("SOURCE", "ASSUMPTION", "ESTIMATE")
_TAG_ORDER = {"ASSUMPTION": 0, "ESTIMATE": 1, "SOURCE": 2}
_MISSING = object()


class ConfigError(RuntimeError):
    """Raised when config.yaml breaks the tagging contract."""


@dataclass(frozen=True)
class Param:
    """One tagged value, as shown on the Assumptions and Sources page."""

    path: str
    value: Any
    unit: str | None
    tag: str
    ref: str | None
    note: str | None

    @property
    def label(self) -> str:
        return self.path


@dataclass
class Config:
    """Loaded configuration plus the registry of every parameter and its tag."""

    raw: dict[str, Any]
    registry: list[Param]
    source_path: str
    config_hash: str

    def get(self, path: str, default: Any = _MISSING) -> Any:
        """Read a dotted path; integers index lists (``zones.A.0.area_m2``)."""
        node: Any = self.raw
        for part in path.split("."):
            if isinstance(node, list):
                try:
                    node = node[int(part)]
                except (ValueError, IndexError) as exc:
                    raise ConfigError(f"bad list index in '{path}' at '{part}'") from exc
            elif isinstance(node, dict):
                if part not in node:
                    if default is not _MISSING:
                        return default
                    raise ConfigError(f"missing config key: {path}")
                node = node[part]
            else:
                raise ConfigError(f"cannot descend into {type(node).__name__} at '{path}'")
        if isinstance(node, dict) and "value" in node:
            return node["value"]
        return node

    def section(self, path: str) -> dict[str, Any]:
        """Return a raw section (e.g. ``zones.A``), keeping the tagged leaves."""
        node: Any = self.raw
        for part in path.split("."):
            if isinstance(node, list):
                node = node[int(part)]
            else:
                if part not in node:
                    raise ConfigError(f"missing config section: {path}")
                node = node[part]
        if isinstance(node, list):
            return {str(index): item for index, item in enumerate(node)}
        if not isinstance(node, dict) or "value" in node:
            raise ConfigError(f"config section '{path}' is not a mapping")
        return node

    def untagged_check(self) -> None:  # pragma: no cover - exercised via load()
        _walk(self.raw, "", [])


def _validate_leaf(path: str, node: dict[str, Any]) -> Param:
    tag = node.get("tag")
    if tag not in VALID_TAGS:
        raise ConfigError(
            f"untagged value at '{path}': tag={tag!r} "
            "(every value must be tagged SOURCE:[ref] or ASSUMPTION)"
        )
    if "unit" not in node:
        raise ConfigError(f"missing unit at '{path}' (tag={tag})")
    ref = node.get("ref")
    note = node.get("note")
    if tag == "SOURCE" and not str(ref or "").strip():
        raise ConfigError(f"SOURCE value at '{path}' needs a non-empty 'ref'")
    if tag == "ASSUMPTION" and not str(note or "").strip():
        raise ConfigError(f"ASSUMPTION value at '{path}' needs a non-empty 'note'")
    if tag == "ESTIMATE" and not str(ref or "").strip():
        raise ConfigError(
            f"ESTIMATE value at '{path}' needs a non-empty 'ref' naming the method"
        )
    return Param(path, node.get("value"), node.get("unit"), tag, ref, note)


def _walk(node: Any, path: str, registry: list[Param]) -> None:
    if isinstance(node, dict) and "value" in node:
        leaf = _validate_leaf(path, node)
        if any(p.path == leaf.path for p in registry):
            raise ConfigError(f"duplicate config path: '{path}'")
        registry.append(leaf)
        return
    if isinstance(node, dict):
        for key, value in node.items():
            _walk(value, f"{path}.{key}" if path else str(key), registry)
        return
    if isinstance(node, list):
        for index, value in enumerate(node):
            _walk(value, f"{path}.{index}" if path else str(index), registry)
        return
    raise ConfigError(
        f"untagged value at '{path}': {node!r} "
        "(wrap it as {value, unit, tag, ref|note})"
    )


def _merge_raw(base: dict[str, Any], overlay: dict[str, Any], path: str = "") -> None:
    """Merge an overlay onto the base, refusing to invent a new parameter.

    An overlay may only change the *value* of a parameter that already exists in
    the base file; a typo cannot silently add an untagged switch.
    """
    for key, value in overlay.items():
        where = f"{path}.{key}" if path else str(key)
        if key not in base:
            raise ConfigError(f"overlay key not in base config: '{where}'")
        existing = base[key]
        if isinstance(value, dict) and "value" not in value:
            if not isinstance(existing, dict) or "value" in existing:
                raise ConfigError(f"overlay section does not match a base section: '{where}'")
            _merge_raw(existing, value, where)
        else:
            base[key] = value


def load_config(
    path: str | Path | None = None,
    overlay: str | Path | None = None,
    v3: bool = False,
    v4: bool = False,
) -> Config:
    """Load and fully validate config.yaml. Raises ConfigError, never defaults.

    ``v3=True`` applies ``config_v3.yaml`` (the switch overlay). With no overlay
    every v3 flag stays off and the frozen v2 model is reproduced exactly.
    """
    config_path = Path(path) if path is not None else CONFIG_PATH
    if not config_path.exists():
        raise ConfigError(f"config file not found: {config_path}")
    # v4 is v3 plus the v4 changes, so it applies the v3 overlay first and the
    # v4 overlay on top. Applying only config_v4.yaml would leave every v3 flag
    # off (coast ceiling, product mass, validation) and silently run v2.
    overlay_paths: list[Path] = []
    if overlay is not None:
        overlay_paths = [Path(overlay)]
    elif v4:
        overlay_paths = [V3_OVERLAY_PATH, V4_OVERLAY_PATH]
    elif v3:
        overlay_paths = [V3_OVERLAY_PATH]
    text = config_path.read_text(encoding="utf-8")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:  # pragma: no cover - only on a broken file
        raise ConfigError(f"config file is not valid YAML: {config_path}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"config file must be a mapping: {config_path}")
    digest_source = text
    for overlay_path in overlay_paths:
        if not overlay_path.exists():
            raise ConfigError(f"overlay config not found: {overlay_path}")
        overlay_text = overlay_path.read_text(encoding="utf-8")
        try:
            overlay_raw = yaml.safe_load(overlay_text)
        except yaml.YAMLError as exc:  # pragma: no cover - only on a broken file
            raise ConfigError(f"overlay config is not valid YAML: {overlay_path}") from exc
        if not isinstance(overlay_raw, dict):
            raise ConfigError(f"overlay config must be a mapping: {overlay_path}")
        _merge_raw(raw, overlay_raw)
        digest_source = f"{digest_source}\n# overlay {overlay_path.name}\n{overlay_text}"
    registry: list[Param] = []
    _walk(raw, "", registry)
    if not registry:
        raise ConfigError("config file has no tagged parameters")
    digest = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()[:16]
    return Config(raw=raw, registry=registry, source_path=str(config_path), config_hash=digest)


def config_with(config: Config, overrides: dict[str, Any]) -> Config:
    """A deep copy of ``config`` with tagged leaf values replaced by dotted path.

    Used for the model-version arms (v1 = chilling term off, v2 = on) and the
    sensitivity arms. The registry is rebuilt from the modified tree, so the
    Assumptions page always shows the values actually in force.
    """
    raw = copy.deepcopy(config.raw)
    for path, value in overrides.items():
        parts = path.split(".")
        node: Any = raw
        for part in parts[:-1]:
            node = node[int(part)] if isinstance(node, list) else node[part]
        leaf = node[parts[-1]]
        if not isinstance(leaf, dict) or "value" not in leaf:
            raise ConfigError(f"override target is not a tagged leaf: '{path}'")
        leaf["value"] = value
    registry: list[Param] = []
    _walk(raw, "", registry)
    label = ",".join(f"{key}={value}" for key, value in sorted(overrides.items()))
    digest = hashlib.sha256(f"{config.config_hash}|{label}".encode("utf-8")).hexdigest()[:16]
    return Config(
        raw=raw,
        registry=registry,
        source_path=config.source_path,
        config_hash=digest,
    )


def registry_rows(config: Config) -> list[dict[str, Any]]:
    """Rows for the Assumptions and Sources page; ASSUMPTIONs always listed first."""
    ordered = sorted(config.registry, key=lambda p: (_TAG_ORDER.get(p.tag, 9), p.path))
    return [
        {
            "parameter": p.path,
            "value": p.value,
            "unit": p.unit or "",
            "tag": p.tag,
            "reference / note": p.note if p.tag == "ASSUMPTION" else p.ref,
        }
        for p in ordered
    ]
