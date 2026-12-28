"""Save / Load / Delete TUI presets modal backed by ``core.presets``."""
from __future__ import annotations

from contextlib import suppress
from typing import Any, Dict, Optional, Tuple

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import QueryError
from textual.screen import ModalScreen
from textual.widgets import Button, Input, Label, Select, Static

from automation_tools.cli.screens.styles import _PRESET_CSS
from automation_tools.core import presets as presets_store

_NO_PRESETS_SENTINEL = "__none__"


class PresetModal(ModalScreen[Optional[Tuple[str, Any]]]):
    """Modal allowing any ToolScreen to load, save, or delete named presets."""

    CSS = _PRESET_CSS

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
    ]

    def __init__(
        self,
        tool_slug: str,
        current_fields: Dict[str, Any],
        *,
        presets_path: Optional[str] = None,
    ) -> None:
        super().__init__()
        self._tool_slug = tool_slug
        self._current_fields = dict(current_fields)
        self._presets_path = presets_path
        self._presets: Dict[str, presets_store.Preset] = {}

    def _reload_options(self) -> list[tuple[str, str]]:
        self._presets = presets_store.load_presets(
            self._presets_path, tool=self._tool_slug
        )
        if not self._presets:
            return [("(no saved presets for this tool)", _NO_PRESETS_SENTINEL)]
        return [
            (
                f"{name} — {p.description}" if p.description else name,
                name,
            )
            for name, p in sorted(self._presets.items())
        ]

    def compose(self) -> ComposeResult:
        """Select saved preset, save current form under a name, or delete."""
        options = self._reload_options()
        initial_val = options[0][1]
        with Vertical(id="preset-dialog"):
            yield Static(f"💾  Presets — {self._tool_slug}", id="preset-title")
            yield Label("Saved presets:", classes="field-label")
            yield Select(options, value=initial_val, allow_blank=False, id="preset-select")
            yield Label("Save current form as:", classes="field-label")
            yield Input(placeholder="e.g. default-fast", id="preset-name")
            yield Static("", id="preset-status")
            with Horizontal(id="preset-row"):
                yield Button("📥 Load", id="preset-load-btn")
                yield Button("💾 Save", id="preset-save-btn")
                yield Button("🗑 Delete", id="preset-del-btn")
                yield Button("✗ Close", id="preset-cancel-btn")

    def _set_status(self, msg: str, style: str = "#94a3b8") -> None:
        with suppress(QueryError):
            self.query_one("#preset-status", Static).update(Text(msg, style=style))

    @on(Button.Pressed, "#preset-load-btn")
    def _on_load(self) -> None:
        selected = str(self.query_one("#preset-select", Select).value)
        if selected == _NO_PRESETS_SENTINEL or selected not in self._presets:
            self._set_status("No preset selected to load.", style="bold #f59e0b")
            return
        self.dismiss(("load", self._presets[selected]))

    @on(Button.Pressed, "#preset-save-btn")
    def _on_save(self) -> None:
        raw_name = self.query_one("#preset-name", Input).value.strip()
        if not raw_name:
            self._set_status("Enter a preset name first.", style="bold #ef4444")
            return
        try:
            preset = presets_store.Preset(
                name=raw_name,
                tool=self._tool_slug,
                fields=self._current_fields,
            )
            presets_store.save_preset(preset, path=self._presets_path)
        except (ValueError, OSError) as exc:
            self._set_status(str(exc), style="bold #ef4444")
            return
        self.dismiss(("saved", raw_name))

    @on(Button.Pressed, "#preset-del-btn")
    def _on_delete(self) -> None:
        selected = str(self.query_one("#preset-select", Select).value)
        if selected == _NO_PRESETS_SENTINEL or selected not in self._presets:
            self._set_status("No preset selected to delete.", style="bold #f59e0b")
            return
        if presets_store.delete_preset(selected, path=self._presets_path):
            options = self._reload_options()
            sel = self.query_one("#preset-select", Select)
            sel.set_options(options)
            sel.value = options[0][1]
            self._set_status(f"Deleted preset '{selected}'.", style="#22c55e")
        else:
            self._set_status(f"Could not delete '{selected}'.", style="bold #ef4444")

    @on(Button.Pressed, "#preset-cancel-btn")
    def _on_cancel(self) -> None:
        self.dismiss(None)

    def action_cancel(self) -> None:
        """Closes the preset manager without changes."""
        self.dismiss(None)


__all__ = ["PresetModal"]
