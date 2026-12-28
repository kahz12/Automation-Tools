"""Shared chrome for every tool screen: base form layout and AI provider mixin.

Stylesheets live in ``cli/screens/styles.py``, live execution and confirm
dialogs in ``cli/screens/execution.py``, file browsing in ``picker.py``, and
preset management in ``preset_modal.py``. All shared primitives are re-exported
here so screen modules and callers share one stable import surface.
"""
from __future__ import annotations

from contextlib import suppress
import os
from typing import Any, Callable, Optional

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, ScrollableContainer
from textual.css.query import QueryError
from textual.screen import Screen
from textual.widgets import (
    Button, Footer, Header, Input, Label, RadioSet, Select, Static, Switch,
)

from automation_tools.ai.base import Capability
from automation_tools.cli.screens.execution import (
    ConfirmModal,
    ExecutionScreen,
    _CURRENT_EXECUTOR,
    _ConsoleSink,
    tui_confirm,
)
from automation_tools.cli.screens.picker import PathPickerModal
from automation_tools.cli.screens.preset_modal import PresetModal
from automation_tools.cli.screens.styles import (
    _CSS, _EXEC_CSS, _MODAL_CSS, _PICKER_CSS, _PRESET_CSS,
)

# Multi-path Input widget IDs where Ctrl+O appends instead of replacing.
_MULTI_PATH_INPUT_IDS = frozenset({
    "create-sources", "img-inputs", "merge-inputs", "merge-input",
})


def _split_path_list(raw: str) -> list[str]:
    """Splits a multi-path field cleanly while tolerating commas inside filenames.

    Accepts:
      - newline-separated paths
      - quoted items (``"/dir/Smith, John.pdf", /dir/b.pdf``)
      - backslash-escaped commas (``/dir/a\\,b.pdf, /dir/c.pdf``)
      - semicolon-separated lists when no unquoted comma is present
      - classic comma-separated lists (``~/a.pdf, ~/b.pdf``)
    """
    text = raw.strip()
    if not text:
        return []

    def _clean(item: str) -> str:
        s = item.strip()
        if len(s) >= 2 and s[0] == s[-1] and s[0] in ("'", '"'):
            s = s[1:-1].strip()
        return os.path.expanduser(s) if s else ""

    if "\n" in text:
        return [p for line in text.splitlines() if (p := _clean(line))]

    def _scan(delimiter: str) -> list[str]:
        parts: list[str] = []
        buf: list[str] = []
        quote: Optional[str] = None
        i = 0
        while i < len(text):
            ch = text[i]
            if ch == "\\" and quote is None and i + 1 < len(text) and text[i + 1] == delimiter:
                buf.append(delimiter)
                i += 2
                continue
            if ch in ("'", '"'):
                if quote is None:
                    quote = ch
                    buf.append(ch)
                elif quote == ch:
                    quote = None
                    buf.append(ch)
                else:
                    buf.append(ch)
                i += 1
                continue
            if ch == delimiter and quote is None:
                parts.append("".join(buf))
                buf = []
                i += 1
                continue
            buf.append(ch)
            i += 1
        parts.append("".join(buf))
        return [p for item in parts if (p := _clean(item))]

    # Prefer ';' as separator when unquoted ';' exists and unquoted ',' does not
    # (or when every comma is inside quotes/filenames like "a,1.pdf; b,2.pdf").
    if ";" in text:
        semi_parts = _scan(";")
        if len(semi_parts) > 1:
            return semi_parts
    return _scan(",")


# ── Base tool screen ───────────────────────────────────────────────────────
class ToolScreen(Screen):
    CSS = _CSS

    # Subclasses supply these two plus `compose_fields`; the surrounding chrome
    # (header panel, error slot, RUN/BACK row) is built once, here.
    TOOL_TITLE = "Tool"
    TOOL_DESC = ""

    # The default selector ("*") focuses the first focusable widget, which is
    # the ScrollableContainer itself, and keystrokes then drive scrolling instead
    # of reaching the form fields. Restrict to actual form widgets.
    AUTO_FOCUS = "Input, RadioSet"

    BINDINGS = [
        Binding("escape", "go_back", "Back"),
        Binding("ctrl+r", "do_run", "Run"),
        Binding("ctrl+o", "browse_path", "Browse path"),
        Binding("ctrl+b", "manage_presets", "Presets"),
    ]

    def compose(self) -> ComposeResult:
        """Standard tool layout. Override `compose_fields`, not this."""
        yield Header()
        with ScrollableContainer(classes="tool-body"):
            yield Static(
                f"[bold #22d3ee]{self.TOOL_TITLE}[/]\n"
                f"[dim #64748b]{self.TOOL_DESC}[/]",
                classes="tool-panel",
            )
            yield from self.compose_fields()
            yield Static("", id="error-msg", classes="error-msg")
            with Horizontal(classes="btn-row"):
                yield Button("▶  RUN", id="run-btn")
                yield Button("← BACK", id="back-btn")
        yield Footer()

    def compose_fields(self) -> ComposeResult:
        """The form fields between the header panel and the buttons."""
        yield from ()

    def action_go_back(self) -> None:
        """Returns to the tool list."""
        self.app.pop_screen()

    def action_browse_path(self) -> None:
        """Opens a visual DirectoryTree modal to fill the focused Input field."""
        focused = self.focused
        if not isinstance(focused, Input) or focused.password:
            self._err("Focus a path field first, then press Ctrl+O to browse.")
            return
        self._clear_err()
        is_multi = focused.id in _MULTI_PATH_INPUT_IDS
        initial = focused.value
        if is_multi:
            existing = _split_path_list(initial)
            initial = existing[-1] if existing else ""

        def _on_picked(chosen: Optional[str]) -> None:
            if not chosen:
                return
            if is_multi:
                formatted = f'"{chosen}"' if "," in chosen else chosen
                current = focused.value.strip()
                focused.value = f"{current}, {formatted}" if current else formatted
            else:
                focused.value = chosen
            focused.focus()

        self.app.push_screen(PathPickerModal(initial_path=initial), _on_picked)

    def _collect_form_fields(self) -> dict[str, Any]:
        """Captures non-secret widget state for saving into a TUI preset."""
        fields: dict[str, Any] = {}
        for widget in self.query("Input, Switch, Select, RadioSet"):
            wid = widget.id
            if not wid:
                continue
            if isinstance(widget, Input):
                # Never serialize secrets (passwords, API keys) to disk.
                if widget.password or "password" in wid or "key" in wid:
                    continue
                fields[wid] = widget.value
            elif isinstance(widget, Switch):
                fields[wid] = bool(widget.value)
            elif isinstance(widget, Select):
                if widget.value is not Select.BLANK:
                    fields[wid] = str(widget.value)
            elif isinstance(widget, RadioSet):
                btn = widget.pressed_button
                if btn is not None and btn.id:
                    fields[wid] = btn.id
        return fields

    def _apply_form_fields(self, fields: dict[str, Any]) -> int:
        """Restores saved preset widget values onto this screen."""
        from textual.widgets import RadioButton

        applied = 0
        for wid, value in fields.items():
            try:
                widget = self.query_one(f"#{wid}")
            except QueryError:
                continue
            if isinstance(widget, Input):
                if widget.password or "password" in wid or "key" in wid:
                    continue
                widget.value = str(value)
                applied += 1
            elif isinstance(widget, Switch):
                widget.value = bool(value)
                applied += 1
            elif isinstance(widget, Select):
                with suppress(Exception):
                    widget.value = value
                    applied += 1
            elif isinstance(widget, RadioSet) and isinstance(value, str):
                with suppress(QueryError):
                    self.query_one(f"#{value}", RadioButton).value = True
                    applied += 1
        return applied

    def action_manage_presets(self) -> None:
        """Opens the Save / Load Preset modal for this tool screen."""
        from automation_tools.core.registry import get_tool

        spec = get_tool(type(self).__name__)
        slug = spec.slug if spec is not None else type(self).__name__.lower()
        current = self._collect_form_fields()

        def _on_done(outcome: Optional[tuple[str, Any]]) -> None:
            if not outcome:
                return
            kind, payload = outcome
            if kind == "load" and hasattr(payload, "fields"):
                count = self._apply_form_fields(payload.fields)
                with suppress(QueryError):
                    slot = self.query_one("#error-msg", Static)
                    slot.update(Text(
                        f"✓  Loaded preset '{payload.name}' ({count} field(s)).",
                        style="bold #22c55e",
                    ))
            elif kind == "saved":
                with suppress(QueryError):
                    slot = self.query_one("#error-msg", Static)
                    slot.update(Text(
                        f"✓  Saved preset '{payload}'.",
                        style="bold #22c55e",
                    ))

        self.app.push_screen(PresetModal(slug, current), _on_done)

    @on(Button.Pressed, "#back-btn")
    def _on_back(self) -> None:
        self.app.pop_screen()

    @on(Button.Pressed, "#run-btn")
    async def _on_run_btn(self) -> None:
        await self.action_do_run()

    async def action_do_run(self) -> None:
        """Validates the form and runs the tool. Every screen overrides it."""
        pass  # Override in subclass

    def _err(self, msg: str) -> None:
        with suppress(QueryError):
            slot = self.query_one("#error-msg", Static)
            slot.update(Text(f"✗  {msg}", style="bold #ef4444"))
            # The slot sits at the bottom of a scrolling body, so on a long
            # form in a short terminal it lands below the fold and pressing RUN
            # looks like nothing happened. Bring it into view.
            slot.scroll_visible()

    def _clear_err(self) -> None:
        with suppress(QueryError):
            self.query_one("#error-msg", Static).update("")

    async def _run_tool(self, fn: Callable, **kwargs) -> None:
        """Push an ExecutionScreen that runs `fn(**kwargs)` inside Textual."""
        from automation_tools.core.registry import get_tool

        spec = get_tool(type(self).__name__)
        if spec is not None and not spec.is_available():
            hint = spec.install_hint() or ""
            self._err(
                f"Optional extra [{spec.extra}] is not installed. Run: {hint}"
            )
            return
        self._clear_err()
        self.app.push_screen(ExecutionScreen(self.TOOL_TITLE, fn, kwargs))

    # ── helpers ─────────────────────────────────────────────────────────
    @staticmethod
    def _rval(radio: RadioSet) -> Optional[str]:
        btn = radio.pressed_button
        return btn.id if btn else None

    @staticmethod
    def _ival(inp: Input) -> str:
        return inp.value.strip()

    # Path fields get the leading ~ expanded, as a shell would have done for
    # the same path typed on the command line. Kept apart from `_ival` because
    # free-text fields (patterns, watermark text) must stay literal.
    @staticmethod
    def _pval(inp: Input) -> str:
        return os.path.expanduser(inp.value.strip())

    @staticmethod
    def _plist(inp: Input) -> list:
        """Parses a multi-path field, expanding ~ and preserving quoted/escaped commas."""
        return _split_path_list(inp.value)

    @staticmethod
    def _bval(sw: Switch) -> bool:
        return sw.value

    def _int(self, inp: Input, name: str, default: int, low: int,
             high: Optional[int] = None) -> Optional[int]:
        """A whole-number field validated against [low, high]; empty means `default`.

        Returns None and displays a clear form error when the input is not a
        whole number or falls outside the allowed range (never silently clamps).
        """
        raw = inp.value.strip()
        if not raw:
            return default
        try:
            value = int(raw)
        except ValueError:
            self._err(f"{name} must be a whole number, not '{raw}'.")
            return None
        if value < low or (high is not None and value > high):
            bounds = f"between {low} and {high}" if high is not None else f"at least {low}"
            self._err(f"{name} must be {bounds}, not {value}.")
            return None
        return value


# ── Provider field mixin ────────────────────────────────────────────────────
class ProviderFieldMixin:
    """The provider picker plus its key field, shared by the five AI screens.

    Each screen declares which capability it needs; the dropdown then only
    offers providers that have it, so the unsupported combination cannot be
    selected in the first place.

    The `refresh_provider_key_field` call each screen makes in `on_mount` is
    redundant today: Textual's `Select._on_mount` assigns `self.value`, which
    posts a `Select.Changed` that lands on `on_select_changed` and does the
    same work. Keep it anyway. That path is an undocumented Textual internal,
    and the explicit call is what stops init from depending on it.

    Note the bubbled `Changed` arrives *after* `on_mount`, so anything a screen
    writes into `#api-key` there gets overwritten. Nothing does that today, but
    it will matter to whoever adds a "remember the last key" feature.
    """

    PROVIDER_CAPABILITY: Optional[Capability] = None  # set by each screen

    def compose_provider_fields(self) -> ComposeResult:
        """Provider selector and API key field for the screen's capability."""
        from automation_tools.ai.base import UnknownProviderError
        from automation_tools.ai.registry import PROVIDERS, providers_with, resolve_name

        capability = self.PROVIDER_CAPABILITY
        if capability is None:
            raise RuntimeError("AI screen did not declare a provider capability")
        names = providers_with(capability)
        # `resolve_name` raises on a name it does not recognise, and a typo in
        # $AI_PROVIDER would otherwise take the whole TUI down the moment this
        # screen is opened. Anything unusable (unknown, or known but lacking
        # this screen's capability) quietly falls back to the first that fits.
        try:
            default = resolve_name()
        except UnknownProviderError:
            default = ""
        current = default if default in names else names[0]

        yield Label("AI provider:", classes="field-label")
        yield Select(
            [(PROVIDERS[n].label, n) for n in names],
            value=current, allow_blank=False, id="provider",
        )
        yield Label("API key (or set the provider's env var):",
                    classes="field-label", id="api-key-label")
        yield Input(placeholder=PROVIDERS[current].key_hint,
                    password=True, id="api-key")
        yield Label("Model (optional, empty = the provider's default):",
                    classes="field-label")
        yield Input(placeholder=self._default_model_hint(current), id="model")

    def _default_model_hint(self, name: str) -> str:
        from automation_tools.ai.registry import PROVIDERS
        model = (
            PROVIDERS[name].model_for(self.PROVIDER_CAPABILITY)
            if self.PROVIDER_CAPABILITY else None
        )
        return f"default: {model}" if model else ""

    def refresh_provider_key_field(self: Any, name: str) -> None:
        """Re-labels and re-fills the key and model fields for the selected provider."""
        from automation_tools.ai.registry import PROVIDERS
        from automation_tools.core.config import get_env_var

        spec = PROVIDERS[name]
        if spec.requires_key:
            key_label = f"API key (or set {spec.env_key}):"
        else:
            key_label = f"API key (optional — local; {spec.env_key}):"
        self.query_one("#api-key-label", Label).update(key_label)
        field = self.query_one("#api-key", Input)
        field.placeholder = spec.key_hint
        field.value = get_env_var(spec.env_key, "") or ""
        # A model name belongs to one provider; carried over to another it
        # would only fail at the API.
        model = self.query_one("#model", Input)
        model.placeholder = self._default_model_hint(name)
        model.value = ""

    # Deliberately the `on_<message>` naming convention rather than `@on`:
    # `@on` handlers are collected by Textual's MessagePump metaclass, which
    # never runs on a plain mixin, so a decorated handler here would be
    # silently dropped. The convention is resolved by walking the MRO, so it
    # survives the mixin. Hence the manual id check `@on` would have done.
    def on_select_changed(self, e: Select.Changed) -> None:
        """Updates the API key field when another provider is chosen."""
        if e.select.id == "provider":
            self.refresh_provider_key_field(str(e.value))

    def _provider_values(self: Any) -> "tuple[str, Optional[str]]":
        """Returns (provider_name, api_key_or_None) from the two fields.

        The name is always a real provider: `allow_blank=False` on the Select
        means it can never hold a blank sentinel.
        """
        name = str(self.query_one("#provider", Select).value)
        key = self._ival(self.query_one("#api-key", Input)) or None
        return name, key

    def _model_value(self: Any) -> Optional[str]:
        """The model typed in, or None for the provider's default."""
        return self._ival(self.query_one("#model", Input)) or None


__all__ = [
    "_CSS",
    "_CURRENT_EXECUTOR",
    "_ConsoleSink",
    "_EXEC_CSS",
    "_MODAL_CSS",
    "_PICKER_CSS",
    "_PRESET_CSS",
    "ConfirmModal",
    "ExecutionScreen",
    "PathPickerModal",
    "PresetModal",
    "ProviderFieldMixin",
    "ToolScreen",
    "tui_confirm",
]
