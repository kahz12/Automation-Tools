"""Shared CLI and TUI presets stored in JSON or TOML (stdlib only).

Presets store named, reusable configurations for any tool:
  - ``args``: CLI argument list for ``atools preset run <name> [extra...]``
  - ``fields``: TUI widget state ``{widget_id: value}`` (never storing passwords)

Lookup checks an explicit ``path`` first, then local ``./presets.toml`` or
``./presets.json`` in the working directory, and finally ``user_data_dir()``
(``presets.json``). Both JSON and TOML files are readable and writable using
only the Python standard library (``json`` and ``tomllib``).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
import re
import tomllib
from typing import Any, Dict, List, Optional

from automation_tools.core import fs
from automation_tools.core.config import state_path
from automation_tools.core.registry import get_tool

# Resolved lazily so importing this module touches nothing on disk.
# Tests may monkeypatch `presets.PRESETS_FILE` to isolate storage.
PRESETS_FILE: Optional[str] = None

_VALID_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


@dataclass(slots=True)
class Preset:
    """One saved tool configuration usable from CLI or TUI."""

    name: str
    tool: str
    args: List[str] = field(default_factory=list)
    fields: Dict[str, Any] = field(default_factory=dict)
    description: str = ""

    def to_dict(self) -> Dict[str, Any]:
        """Serialisable mapping representation."""
        out: Dict[str, Any] = {"tool": self.tool}
        if self.description:
            out["description"] = self.description
        if self.args:
            out["args"] = list(self.args)
        if self.fields:
            out["fields"] = dict(self.fields)
        return out

    @classmethod
    def from_dict(cls, name: str, raw: Dict[str, Any]) -> "Preset":
        """Builds a Preset from a parsed JSON/TOML table."""
        tool = str(raw.get("tool", "")).strip()
        args_raw = raw.get("args") or []
        args = [str(a) for a in args_raw] if isinstance(args_raw, list) else []
        fields_raw = raw.get("fields") or {}
        fields = dict(fields_raw) if isinstance(fields_raw, dict) else {}
        desc = str(raw.get("description", "") or "")
        return cls(name=name, tool=tool, args=args, fields=fields, description=desc)


def validate_preset_name(name: str) -> str:
    """Validates and normalizes a preset identifier."""
    cleaned = name.strip()
    if not _VALID_NAME_RE.match(cleaned):
        raise ValueError(
            f"Invalid preset name '{name}'. Use 1-64 letters, digits, '.', '_' or '-'."
        )
    return cleaned


def default_presets_path() -> str:
    """Default file where presets are written when no explicit ``--file`` is given."""
    if PRESETS_FILE:
        return PRESETS_FILE
    for local_name in ("presets.toml", "presets.json"):
        candidate = os.path.join(os.getcwd(), local_name)
        if os.path.isfile(candidate):
            return candidate
    return state_path("presets.json")


def _search_files(path: Optional[str]) -> List[str]:
    """Files to read in lowest-to-highest precedence order."""
    if path:
        return [path] if os.path.isfile(path) else []
    if PRESETS_FILE:
        return [PRESETS_FILE] if os.path.isfile(PRESETS_FILE) else []

    files: List[str] = []
    global_json = state_path("presets.json")
    global_toml = state_path("presets.toml")
    for candidate in (global_json, global_toml):
        if os.path.isfile(candidate):
            files.append(candidate)
    cwd = os.getcwd()
    for local_name in ("presets.json", "presets.toml"):
        candidate = os.path.join(cwd, local_name)
        if os.path.isfile(candidate) and os.path.abspath(candidate) not in {
            os.path.abspath(f) for f in files
        }:
            files.append(candidate)
    return files


def _read_file(path: str) -> Dict[str, Preset]:
    """Parses one JSON or TOML presets file."""
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as fh:
        raw_bytes = fh.read()
    if not raw_bytes.strip():
        return {}
    if ext == ".toml":
        doc = tomllib.loads(raw_bytes.decode("utf-8"))
    else:
        doc = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(doc, dict):
        return {}

    table = doc.get("presets", doc)
    if not isinstance(table, dict):
        return {}

    result: Dict[str, Preset] = {}
    for name, entry in table.items():
        if isinstance(entry, dict) and entry.get("tool"):
            result[str(name)] = Preset.from_dict(str(name), entry)
    return result


def _toml_value(value: Any) -> str:
    """Formats a primitive/list Python value as valid TOML."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return "[" + ", ".join(_toml_value(v) for v in value) + "]"
    return json.dumps(str(value), ensure_ascii=False)


def _dump_toml(presets: Dict[str, Preset]) -> str:
    """Serializes presets into clean, deterministic TOML."""
    lines: List[str] = ["# Automation-Tools presets"]
    for name in sorted(presets):
        p = presets[name]
        lines.append("")
        lines.append(f'[presets."{name}"]')
        lines.append(f"tool = {_toml_value(p.tool)}")
        if p.description:
            lines.append(f"description = {_toml_value(p.description)}")
        if p.args:
            lines.append(f"args = {_toml_value(p.args)}")
        if p.fields:
            lines.append(f'[presets."{name}".fields]')
            for k in sorted(p.fields):
                val = p.fields[k]
                if val is not None:
                    lines.append(f'"{k}" = {_toml_value(val)}')
    return "\n".join(lines) + "\n"


def _write_file(path: str, presets: Dict[str, Preset]) -> None:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".toml":
        content = _dump_toml(presets)
    else:
        payload = {"presets": {name: presets[name].to_dict() for name in sorted(presets)}}
        content = json.dumps(payload, indent=2, ensure_ascii=False) + "\n"
    with fs.atomic_write(path, mode="w", encoding="utf-8", create_parents=True) as fh:
        fh.write(content)


def load_presets(
    path: Optional[str] = None,
    *,
    tool: Optional[str] = None,
) -> Dict[str, Preset]:
    """Loads presets from ``path`` (or global + local search paths), optionally filtered by ``tool``."""
    merged: Dict[str, Preset] = {}
    for candidate in _search_files(path):
        try:
            merged.update(_read_file(candidate))
        except (OSError, ValueError):
            continue
    if tool:
        spec = get_tool(tool)
        slug = spec.slug if spec is not None else tool.strip().lower()
        return {k: v for k, v in merged.items() if v.tool == slug}
    return merged


def get_preset(name: str, path: Optional[str] = None) -> Optional[Preset]:
    """Looks up a single preset by name."""
    return load_presets(path).get(name)


def save_preset(preset: Preset, path: Optional[str] = None) -> str:
    """Saves or updates ``preset`` atomically and returns the file path written."""
    name = validate_preset_name(preset.name)
    spec = get_tool(preset.tool)
    if spec is None:
        raise ValueError(f"Unknown tool '{preset.tool}'.")
    target = path or default_presets_path()
    existing = _read_file(target) if os.path.isfile(target) else {}
    existing[name] = Preset(
        name=name,
        tool=spec.slug,
        args=list(preset.args),
        fields=dict(preset.fields),
        description=preset.description,
    )
    _write_file(target, existing)
    return target


def delete_preset(name: str, path: Optional[str] = None) -> bool:
    """Deletes ``name`` from ``path`` (or default file). Returns True if removed."""
    target = path or default_presets_path()
    if not os.path.isfile(target):
        return False
    existing = _read_file(target)
    if name not in existing:
        return False
    del existing[name]
    _write_file(target, existing)
    return True


__all__ = [
    "PRESETS_FILE",
    "Preset",
    "default_presets_path",
    "delete_preset",
    "get_preset",
    "load_presets",
    "save_preset",
    "validate_preset_name",
]
