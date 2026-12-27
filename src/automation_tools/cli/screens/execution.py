"""TUI execution view, confirmation modal, and Rich-to-RichLog console sink."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from contextvars import ContextVar
import inspect
import threading
from typing import Any, Callable, Optional

from rich.text import Text
from textual import on
from textual.app import ComposeResult, ScreenError
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import QueryError
from textual.screen import ModalScreen, Screen
from textual.widgets import Button, Footer, Header, ProgressBar, RichLog, Static

from automation_tools.cli.screens.styles import _EXEC_CSS, _MODAL_CSS
from automation_tools.core import cancel
from automation_tools.core.cli import exit_code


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


__all__ = [
    "_ConsoleSink",
    "_CURRENT_EXECUTOR",
    "ConfirmModal",
    "ExecutionScreen",
    "tui_confirm",
]
