"""CoolNest configuration loader.

Round 1 proposal, section 1 rule 1: every parameter in config.yaml carries a tag, either
``SOURCE`` with a reference or ``ASSUMPTION`` with a note. The loader walks the
whole file and raises :class:`ConfigError` on any value that is untagged (or that
claims SOURCE without a reference, or ASSUMPTION without a note). Nothing is
silently defaulted: if it is not in config.yaml with a tag, it is not allowed.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

CONFIG_PATH = Path(__file__).resolve().parent / "config.yaml"

VALID_TAGS = ("SOURCE", "ASSUMPTION")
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


def load_config(path: str | Path | None = None) -> Config:
    """Load and fully validate config.yaml. Raises ConfigError, never defaults."""
    config_path = Path(path) if path is not None else CONFIG_PATH
    if not config_path.exists():
        raise ConfigError(f"config file not found: {config_path}")
    text = config_path.read_text(encoding="utf-8")
    try:
        raw = yaml.safe_load(text)
    except yaml.YAMLError as exc:  # pragma: no cover - only on a broken file
        raise ConfigError(f"config file is not valid YAML: {config_path}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"config file must be a mapping: {config_path}")
    registry: list[Param] = []
    _walk(raw, "", registry)
    if not registry:
        raise ConfigError("config file has no tagged parameters")
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return Config(raw=raw, registry=registry, source_path=str(config_path), config_hash=digest)


def registry_rows(config: Config) -> list[dict[str, Any]]:
    """Rows for the Assumptions and Sources page; ASSUMPTIONs always listed first."""
    ordered = sorted(config.registry, key=lambda p: (p.tag != "ASSUMPTION", p.path))
    return [
        {
            "parameter": p.path,
            "value": p.value,
            "unit": p.unit or "",
            "tag": p.tag,
            "reference / note": p.ref if p.tag == "SOURCE" else p.note,
        }
        for p in ordered
    ]
