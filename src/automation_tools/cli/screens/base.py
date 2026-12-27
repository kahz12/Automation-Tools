"""Shared chrome for every tool screen: the layout, the execution view
and the confirm modal.

The 27 tool screens live beside this file, grouped the way the menu
groups them.
"""
from __future__ import annotations

import asyncio
from contextvars import ContextVar
import inspect
import os
import threading
from typing import Any, Callable, Optional
from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical, ScrollableContainer
from textual.screen import ModalScreen, Screen
from textual.widgets import (
    Button, Footer, Header, Input, Label, ProgressBar, RadioSet, RichLog, Select,
    Static, Switch,
)
from automation_tools.ai.base import Capability
from automation_tools.core import cancel
from automation_tools.core.cli import exit_code
from contextlib import suppress
from textual.app import ScreenError
from textual.css.query import QueryError


# ── Shared CSS ─────────────────────────────────────────────────────────────
_CSS = """
Screen {
    background: #080810;
}
Header {
    background: #0d0d1a;
    color: #22d3ee;
    text-style: bold;
}
Footer {
    background: #0d0d1a;
    color: #7c3aed;
}
ScrollableContainer.tool-body {
    background: #080810;
    scrollbar-color: #7c3aed #080810;
    scrollbar-color-active: #22d3ee #080810;
    scrollbar-corner-color: #080810;
    padding: 0 0 2 0;
}
.tool-panel {
    border: heavy #7c3aed;
    padding: 1 2;
    margin: 1 2 1 2;
    height: auto;
}
.section-sep {
    color: #7c3aed;
    text-style: bold;
    margin: 1 2 0 2;
    height: 1;
}
.field-label {
    color: #64748b;
    margin: 0 2 0 2;
    height: 1;
}
Input {
    border: tall #475569;
    background: #11111d;
    color: #e2e8f0;
    margin: 0 2 1 2;
}
Input:focus {
    border: tall #22d3ee;
    background: #1a1a2e;
}
Input.-invalid {
    border: tall #ef4444;
}
Select {
    margin: 0 2 1 2;
    height: auto;
}
Select SelectCurrent {
    border: tall #475569;
    background: #11111d;
    color: #e2e8f0;
}
Select:focus SelectCurrent {
    border: tall #22d3ee;
    background: #1a1a2e;
}
Select SelectOverlay {
    border: tall #22d3ee;
    background: #11111d;
    color: #e2e8f0;
}
RadioSet {
    background: #080810;
    border: tall #374151;
    margin: 0 2 1 2;
    height: auto;
    padding: 0 1;
}
RadioSet:focus {
    border: tall #22d3ee;
}
RadioButton {
    color: #64748b;
    background: #080810;
}
RadioButton.-selected {
    color: #22d3ee;
    text-style: bold;
}
Switch {
    margin: 0 2 1 2;
}
Switch > .switch--slider {
    color: #374151;
}
Switch.-on > .switch--slider {
    color: #22d3ee;
}
.sub-section {
    margin: 0;
    padding: 0;
    height: auto;
}
.error-msg {
    margin: 0 2 1 2;
    height: auto;
    min-height: 1;
}
.btn-row {
    margin: 1 2 0 2;
    height: auto;
}
#run-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    margin-right: 1;
    min-width: 18;
    text-style: bold;
}
#run-btn:hover {
    background: #22d3ee;
    color: #080810;
    text-style: bold;
    border: heavy #22d3ee;
}
#run-btn:focus {
    background: #a78bfa;
    border: heavy #22d3ee;
}
#back-btn {
    background: #0d0d1a;
    color: #7c3aed;
    border: heavy #374151;
    min-width: 12;
}
#back-btn:hover {
    background: #1a0a2e;
    border: heavy #7c3aed;
}
"""


# ── Execution screen CSS ───────────────────────────────────────────────────
_EXEC_CSS = _CSS + """
#exec-title {
    color: #22d3ee;
    text-style: bold;
    margin: 1 2 0 2;
    height: auto;
}
#exec-log {
    background: #050508;
    border: heavy #7c3aed;
    margin: 1 2 0 2;
    height: 1fr;
    scrollbar-color: #7c3aed #050508;
    scrollbar-color-active: #22d3ee #050508;
    color: #e2e8f0;
}
#exec-status {
    color: #a78bfa;
    margin: 0 2 0 2;
    height: 1;
    text-style: italic;
}
#exec-progress {
    margin: 0 2 0 2;
    height: 1;
}
#exec-cancel-btn {
    background: #7f1d1d;
    color: #ffffff;
    border: heavy #ef4444;
    min-width: 18;
    text-style: bold;
}
#exec-cancel-btn:hover {
    background: #ef4444;
    color: #080810;
    border: heavy #fca5a5;
}
#exec-cancel-btn:disabled {
    background: #0d0d1a;
    color: #374151;
    border: heavy #1f2937;
}
ExecutionScreen #back-btn:disabled {
    background: #0d0d1a;
    color: #374151;
    border: heavy #1f2937;
}
ExecutionScreen #back-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    text-style: bold;
}
ExecutionScreen #back-btn:hover {
    background: #22d3ee;
    color: #080810;
    border: heavy #22d3ee;
}
"""


# ── Confirm modal CSS ──────────────────────────────────────────────────────
_MODAL_CSS = """
ConfirmModal {
    align: center middle;
}
#confirm-dialog {
    background: #0d0d1a;
    border: heavy #7c3aed;
    padding: 1 2;
    width: 64;
    height: auto;
}
#confirm-msg {
    color: #e2e8f0;
    margin: 0 0 1 0;
    height: auto;
}
#confirm-row {
    height: auto;
    align: center middle;
    margin-top: 1;
}
ConfirmModal Button {
    margin: 0 1;
    min-width: 14;
}
#yes-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    text-style: bold;
}
#yes-btn:hover {
    background: #22d3ee;
    color: #080810;
    border: heavy #22d3ee;
}
#no-btn {
    background: #0d0d1a;
    color: #ef4444;
    border: heavy #374151;
    text-style: bold;
}
#no-btn:hover {
    background: #1a0000;
    border: heavy #ef4444;
}
"""


# ── Sink: rich Console output → Textual RichLog ────────────────────────────
class _ConsoleSink:
    """File-like target installed onto rich.Console.

    Each `write(data)` chunk arrives on a worker thread; we split by newlines
    and forward each line to the RichLog via `App.call_from_thread`, parsing
    ANSI escapes back into a `rich.text.Text` renderable so colours survive.
    """

    def __init__(self, app, rich_log: RichLog, on_line: Optional[Callable[[], None]] = None) -> None:
        self._app = app
        self._rich_log = rich_log
        self._on_line = on_line
        self._pending = ""
        self._lock = threading.Lock()
        self._closed = False

    def close(self) -> None:
        """Stops accepting late output from abandoned worker threads."""
        with self._lock:
            self._closed = True
            self._pending = ""

    def write(self, data: str) -> int:
        """Buffers the text and sends every complete line to the log."""
        if not data:
            return 0
        lines: list[str] = []
        with self._lock:
            if self._closed:
                return len(data)
            self._pending += data
            while "\n" in self._pending:
                line, self._pending = self._pending.split("\n", 1)
                lines.append(line)
        for line in lines:
            self._emit(line)
        return len(data)

    def flush(self) -> None:
        """Sends whatever is left in the buffer as a last line."""
        with self._lock:
            if self._closed or not self._pending:
                return
            line = self._pending
            self._pending = ""
        self._emit(line)

    def isatty(self) -> bool:
        """Reports a terminal so Rich keeps colours and styles."""
        return True

    def _emit(self, line: str) -> None:
        if self._on_line is not None:
            # The activity indicator is cosmetic: a screen being torn down must not stop the log.
            with suppress(QueryError, RuntimeError):
                self._on_line()
        # call_from_thread raises RuntimeError once the app has stopped.
        with suppress(RuntimeError):
            text = Text.from_ansi(line) if line else Text("")
            if threading.current_thread() is threading.main_thread():
                self._rich_log.write(text)
            else:
                self._app.call_from_thread(self._rich_log.write, text)


# ── Confirm modal ──────────────────────────────────────────────────────────
class ConfirmModal(ModalScreen[bool]):
    CSS = _MODAL_CSS

    BINDINGS = [
        Binding("escape", "deny", "No"),
        Binding("y", "approve", "Yes"),
        Binding("n", "deny", "No"),
    ]

    def __init__(self, message: str, default: bool = False) -> None:
        super().__init__()
        self._message = message
        self._default = default

    def compose(self) -> ComposeResult:
        """Question with Yes and No buttons."""
        with Vertical(id="confirm-dialog"):
            # A Text, not markup: the message can carry a file name.
            yield Static(Text.assemble(("?", "bold #22d3ee"), f"  {self._message}"),
                         id="confirm-msg")
            with Horizontal(id="confirm-row"):
                yield Button("✓  Yes", id="yes-btn")
                yield Button("✗  No", id="no-btn")

    def on_mount(self) -> None:
        """Focuses the button for the default answer."""
        target = "#yes-btn" if self._default else "#no-btn"
        with suppress(QueryError):
            self.query_one(target, Button).focus()

    @on(Button.Pressed, "#yes-btn")
    def _yes(self) -> None:
        self.dismiss(True)

    @on(Button.Pressed, "#no-btn")
    def _no(self) -> None:
        self.dismiss(False)

    def action_approve(self) -> None:
        """Closes the dialog answering yes."""
        self.dismiss(True)

    def action_deny(self) -> None:
        """Closes the dialog answering no."""
        self.dismiss(False)


# ── In-flow confirm helper (worker-thread side) ────────────────────────────
_CURRENT_EXECUTOR: ContextVar[Optional["ExecutionScreen"]] = ContextVar(
    "atools_tui_executor", default=None
)


def tui_confirm(message: str, default: bool = False) -> bool:
    """Show a Textual confirm modal from a worker thread, block until answer.

    Never falls back to ``default=True`` once the executor is gone: an unshown
    prompt must always decline rather than approve a destructive step.
    """
    executor = _CURRENT_EXECUTOR.get()
    if executor is None:
        return False
    return executor.confirm_blocking(message, default)


# ── Execution screen ───────────────────────────────────────────────────────
class ExecutionScreen(Screen):
    CSS = _EXEC_CSS

    BINDINGS = [
        Binding("escape", "go_back", "Cancel / back"),
        Binding("ctrl+c", "cancel", "Cancel"),
    ]

    def __init__(self, title: str, fn: Callable, kwargs: dict) -> None:
        super().__init__()
        self._title = title
        self._fn = fn
        self._kwargs = kwargs
        self._done = False
        self._failed = False
        self._stopped = False
        self._cancel_requested = False
        self._cancel_event = threading.Event()
        self._output_lines = 0
        self._tool_reports_progress = False
        # Optional hooks are passed only to a callable that names them in its
        # signature, so a tool that does not use them needs no extra
        # parameters, and a wrapper that takes **kwargs is never handed
        # internal arguments it would forward blindly.
        self._fn_params: Any = {}
        # Builtins and C callables have no inspectable signature.
        with suppress(TypeError, ValueError):
            self._fn_params = inspect.signature(fn).parameters
        self._confirm_modal: Optional[ConfirmModal] = None

    @property
    def cancel_event(self) -> threading.Event:
        """Event passed to tools that opt into cooperative cancellation."""
        return self._cancel_event

    def compose(self) -> ComposeResult:
        """Title, live log, progress bar, status line and buttons."""
        yield Header()
        yield Static(f"[bold #22d3ee]▶  {self._title}[/]", id="exec-title")
        yield RichLog(
            id="exec-log", wrap=True, markup=False,
            highlight=False, auto_scroll=True, max_lines=20000,
        )
        yield ProgressBar(total=None, id="exec-progress", show_eta=False)
        yield Static("[bold #a78bfa]●  Running…[/]", id="exec-status")
        with Horizontal(classes="btn-row"):
            yield Button("■  CANCEL", id="exec-cancel-btn")
            yield Button("← BACK", id="back-btn", disabled=True)
        yield Footer()

    def on_mount(self) -> None:
        # Keep the worker alive while cancellation is requested.  Textual's
        # Worker.cancel() would only cancel the coroutine awaiting
        # ``to_thread``; the underlying thread could keep writing files after
        # the screen had already reported completion.  Stopping the tool is
        # what `core.cancel` is for.
        """Starts the tool in a worker as soon as the screen appears."""
        self.run_worker(self._execute(), exclusive=True)

    async def _execute(self) -> None:
        token = _CURRENT_EXECUTOR.set(self)

        from automation_tools.core import prompt
        from automation_tools.core.logger import redirect_console

        rich_log = self.query_one("#exec-log", RichLog)
        sink = _ConsoleSink(self.app, rich_log, self._record_output_line)

        # Everything the tool prints goes to the log pane, and anything it asks
        # comes back as a modal. Both are scoped to this block, so neither can
        # outlive the run.
        try:
            with redirect_console(sink), prompt.confirm_backend(tui_confirm):
                await asyncio.to_thread(self._run_sync)
        finally:
            # This also runs when the app quits mid-run. The thread behind
            # to_thread does not stop with the await, and asyncio waits for it
            # on the way out, so a tool left running would keep the process
            # alive after the screen had gone.
            self._cancel_event.set()
            sink.flush()
            sink.close()
            _CURRENT_EXECUTOR.reset(token)
            self._done = True
            # We're back on the event-loop thread here (asyncio.to_thread
            # has returned), so call _mark_done directly rather than via
            # call_from_thread (which would raise RuntimeError).
            with suppress(QueryError, RuntimeError):
                self._mark_done()

    def _run_sync(self) -> None:
        from automation_tools.core.logger import console, print_error
        call_kwargs = dict(self._kwargs)
        takes_event = "cancel_event" in self._fn_params
        if takes_event:
            call_kwargs["cancel_event"] = self._cancel_event
        if "progress_callback" in self._fn_params:
            call_kwargs["progress_callback"] = self.update_progress
        try:
            # Opened here, on the tool's own thread: `_execute` is gone the
            # moment the app quits, and the tool still has to hear about it.
            with cancel.scope(self._cancel_event):
                self._failed = exit_code(self._fn(**call_kwargs)) != 0
            # A tool handed the event itself returns instead of raising.
            self._stopped = takes_event and self._cancel_requested
        except cancel.Cancelled:
            self._stopped = True
            console.print("\n[dim #f59e0b]Stopped at a safe point.[/]")
        except KeyboardInterrupt:
            console.print("\n[dim #64748b]Interrupted.[/]")
        # Boundary: whatever a tool raises is shown in the log instead of killing the app.
        except Exception as exc:
            import traceback
            self._failed = True
            print_error(str(exc))
            # markup=False: a traceback is source code, full of brackets.
            console.print(traceback.format_exc().rstrip(), style="dim #4b5563",
                          markup=False, highlight=False)

    def _record_output_line(self) -> None:
        """Keep an honest activity indicator when a tool has no callback."""
        self._output_lines += 1
        if self._cancel_requested or self._tool_reports_progress:
            return
        self._show_progress(
            message=(
                f"Running… · {self._output_lines} output step(s)"
            )
        )

    def update_progress(
        self,
        current: Optional[float] = None,
        total: Optional[float] = None,
        message: Optional[str] = None,
    ) -> None:
        """Thread-safe progress hook for cooperative tool functions."""
        self._tool_reports_progress = True
        self._show_progress(current, total, message)

    def _show_progress(
        self,
        current: Optional[float] = None,
        total: Optional[float] = None,
        message: Optional[str] = None,
    ) -> None:
        def _update() -> None:
            # The bar is gone once the screen has been dismissed.
            with suppress(QueryError):
                bar = self.query_one("#exec-progress", ProgressBar)
                if total is not None:
                    bar.update(total=max(0.0, total))
                if current is not None:
                    bar.update(progress=max(0.0, current))
                elif total is None and bar.total is None:
                    # Only a bar with no known end may simply tick along; on
                    # one with a total this would count printed lines as work.
                    bar.update(advance=1)
                if message:
                    self._set_status(Text(f"●  {message}", style="bold #a78bfa"))

        # ``update_progress`` is normally called by the ``to_thread`` worker,
        # but tests and a few integrations call it on the UI thread directly.
        # Textual's ``call_from_thread`` waits for the callback and therefore
        # must never be used from the event-loop thread (it would deadlock).
        if threading.current_thread() is threading.main_thread():
            _update()
            return
        try:
            self.app.call_from_thread(_update)
        except RuntimeError:
            # Useful for unit tests calling the hook before the app loop has
            # started, and harmless if the screen has already been unmounted.
            _update()

    def _set_status(self, message: Any) -> None:
        with suppress(QueryError):
            self.query_one("#exec-status", Static).update(message)

    def _request_cancel(self) -> None:
        if self._done or self._cancel_requested:
            return
        self._cancel_requested = True
        self._cancel_event.set()
        self._set_status(
            "[bold #f59e0b]⚠  Cancellation requested…[/] "
            "[dim #94a3b8]stopping at the next safe point.[/]"
        )
        with suppress(QueryError):
            self.query_one("#exec-cancel-btn", Button).disabled = True
        self._close_confirm()

    def _close_confirm(self) -> None:
        """Dismisses an open confirmation so its worker can unwind."""
        modal = self._confirm_modal
        if modal is not None:
            # Already dismissed.
            with suppress(ScreenError):
                modal.dismiss(False)

    def action_cancel(self) -> None:
        """Asks the running tool to stop at its next safe point."""
        self._request_cancel()

    def _mark_done(self) -> None:
        # The screen may already have been dismissed.
        with suppress(QueryError):
            if self._stopped:
                status = (
                    "[bold #f59e0b]■  Canceled safely.[/]  "
                    "[dim #94a3b8]No further writes will be started. Press Esc or ← BACK.[/]"
                )
            elif self._failed:
                status = (
                    "[bold #ef4444]✗  Finished with errors.[/]  "
                    "[dim #94a3b8]See the log above. Press Esc or ← BACK to return.[/]"
                )
            elif self._cancel_requested:
                status = (
                    "[bold #22c55e]✓  Done.[/]  "
                    "[dim #94a3b8]It finished before the cancel could stop it. Press Esc or ← BACK.[/]"
                )
            else:
                status = (
                    "[bold #22c55e]✓  Done.[/]  "
                    "[dim #94a3b8]Press Esc or ← BACK to return.[/]"
                )
            self.query_one("#exec-status", Static).update(status)
            btn = self.query_one("#back-btn", Button)
            btn.disabled = False
            self.query_one("#exec-cancel-btn", Button).disabled = True
            btn.focus()

    def action_go_back(self) -> None:
        """Returns to the form once the tool has finished; while it runs, asks it to stop."""
        if self._done:
            self.app.pop_screen()
        else:
            self._request_cancel()

    @on(Button.Pressed, "#exec-cancel-btn")
    def _on_cancel(self) -> None:
        self._request_cancel()

    @on(Button.Pressed, "#back-btn")
    def _on_back(self) -> None:
        if self._done:
            self.app.pop_screen()

    # ── confirm bridge (called from worker thread) ─────────────────────
    def confirm_blocking(self, message: str, default: bool = False) -> bool:
        # A cancel ends the run rather than answering the question. `default`
        # only picks the button the modal opens on, so a yes would go ahead with
        # what was being asked; and even a no is not enough, because "keep the
        # originals?" being declined does not stop the vault from encrypting.
        """Shows a yes/no dialog from the tool's worker thread and waits for the answer."""
        self._raise_if_cancelled()
        event = threading.Event()
        result = [False]

        def _show() -> None:
            def _on_dismiss(answer: Optional[bool]) -> None:
                result[0] = bool(answer)
                event.set()
                self._confirm_modal = None
            self._confirm_modal = ConfirmModal(message, default)
            self.app.push_screen(self._confirm_modal, _on_dismiss)

        try:
            self.app.call_from_thread(_show)
        except RuntimeError:  # the app has stopped
            return False
        while not event.wait(0.1):
            if self._cancel_event.is_set():
                # Left up, the modal would keep the keyboard after the tool ended.
                with suppress(RuntimeError):
                    self.app.call_from_thread(self._close_confirm)
                break
        self._raise_if_cancelled()
        return result[0]

    def _raise_if_cancelled(self) -> None:
        if self._cancel_event.is_set():
            raise cancel.Cancelled()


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
        """A comma-separated list of paths, each with its ~ expanded."""
        return [os.path.expanduser(p.strip()) for p in inp.value.split(",") if p.strip()]

    @staticmethod
    def _bval(sw: Switch) -> bool:
        return sw.value

    def _int(self, inp: Input, name: str, default: int, low: int,
             high: Optional[int] = None) -> Optional[int]:
        """A whole-number field, clamped to [low, high]; empty means `default`.

        None, with the reason shown on the form, when it is not a number.
        Falling back to the default instead would run the tool with a value
        nobody typed: "1O0" MB (a letter O) would quietly become 100.
        """
        raw = inp.value.strip()
        if not raw:
            value = default
        else:
            try:
                value = int(raw)
            except ValueError:
                self._err(f"{name} must be a whole number, not '{raw}'.")
                return None
        value = max(low, value)
        return value if high is None else min(high, value)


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
        model = PROVIDERS[name].model_for(self.PROVIDER_CAPABILITY) if self.PROVIDER_CAPABILITY else None
        return f"default: {model}" if model else ""

    def refresh_provider_key_field(self: Any, name: str) -> None:
        """Re-labels and re-fills the key and model fields for the selected provider."""
        from automation_tools.ai.registry import PROVIDERS
        from automation_tools.core.config import get_env_var

        spec = PROVIDERS[name]
        self.query_one("#api-key-label", Label).update(
            f"API key (or set {spec.env_key}):"
        )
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
