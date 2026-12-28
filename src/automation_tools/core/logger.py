from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import logging
import os
import re
from typing import Any, Iterator, Optional

from rich.console import Console
from rich.errors import MarkupError, StyleError
from rich.text import Text

# What rich's parser takes for a tag, including any backslashes escaping it.
_TAG_RE = re.compile(r"(\\*)\[([a-z#/@][^\[]*?)\]")


class SafeConsole(Console):
    """A console where text from the outside world cannot act as markup.

    Nearly every message here is an f-string with a path, a URL or an exception
    dropped into it, and rich parses the finished string. Left to the plain
    Console, a file called "a [copy].txt" would print as "a .txt", right
    before asking whether to delete it, and a stray "[/x]" would raise
    MarkupError and take the tool down with it. Escaping every value at every
    call site is what nobody remembers to do, so it happens here instead: a
    bracketed word that is not a real style is shown as written.

    A value that happens to spell a style, like "[red]", still reads as one.
    Anything that must be shown exactly, such as a password, has to be passed
    as a `Text`.
    """

    def _is_style(self, tag: str) -> bool:
        name = tag[1:] if tag.startswith("/") else tag
        if not name:  # "[/]" closes whatever is open.
            return True
        try:
            self.get_style(name)
        except StyleError:
            return False
        return True

    def _escape_foreign_tags(self, text: str) -> str:
        def fix(match: re.Match[str]) -> str:
            """Escapes a [tag] that is not a Rich style, unless it is already escaped."""
            slashes, tag = match.groups()
            if len(slashes) % 2 or self._is_style(tag):
                return match.group(0)
            return f"{slashes}\\[{tag}]"
        return _TAG_RE.sub(fix, text)

    def render_str(self, text: str, **kwargs: Any) -> Text:
        """Renders the text, treating unknown [tags] as literal text instead of markup."""
        if kwargs.get("markup") is False:
            return super().render_str(text, **kwargs)
        try:
            return super().render_str(self._escape_foreign_tags(text), **kwargs)
        except MarkupError:
            # A real style word closing nothing, such as a lone "[/bold]".
            return super().render_str(text, **{**kwargs, "markup": False})


_redirected_console: ContextVar[Optional[SafeConsole]] = ContextVar(
    "atools_redirected_console", default=None
)


class _ContextSafeConsole(SafeConsole):
    """Thread- and context-safe singleton proxy over ``SafeConsole``.

    Tools bind ``from automation_tools.core.logger import console`` at import
    time. Instead of mutating the shared instance in place via ``__init__``
    (which replaces Rich's internal RLock on a live console and races with
    abandoned worker threads), ``redirect_console`` installs a dedicated
    ``SafeConsole`` in a ``ContextVar`` and this proxy forwards attribute
    access to it.
    """

    def __getattribute__(self, name: str) -> Any:
        if name in ("__class__", "__dict__"):
            return object.__getattribute__(self, name)
        target = _redirected_console.get()
        if target is not None:
            return getattr(target, name)
        return object.__getattribute__(self, name)

    def __setattr__(self, name: str, value: Any) -> None:
        target = _redirected_console.get()
        if target is not None:
            setattr(target, name, value)
            return
        object.__setattr__(self, name, value)


console: SafeConsole = _ContextSafeConsole()


@contextmanager
def redirect_console(file: Any, width: int = 100) -> Iterator[SafeConsole]:
    """Routes everything the tools print in this context into ``file``.

    Disables Rich's legacy Windows console mode because redirected output goes
    to an in-memory sink (ANSI parsed by Textual or tests), never a raw Win32
    console handle, keeping ANSI emission and exact ``width`` uniform across OSes.
    """
    target = SafeConsole(
        file=file,
        force_terminal=True,
        color_system="truecolor",
        legacy_windows=False,
        width=width,
        height=25,
    )
    token = _redirected_console.set(target)
    try:
        yield console
    finally:
        _redirected_console.reset(token)


# Every colour the project uses, in one place so the CLI and the TUI agree.
PALETTE = {
    "primary": "#7c3aed",      # Purple: Main theme color.
    "primary_soft": "#a78bfa",  # Soft Purple: Used for dividers and secondary UI.
    "accent": "#22d3ee",       # Cyan: Highlights and primary actions.
    "accent_soft": "#67e8f9",   # Soft Cyan: Secondary highlights.
    "success": "#22c55e",      # Green: Success messages and indicators.
    "warning": "#f59e0b",      # Amber: Warnings and cautions.
    "danger": "#ef4444",       # Red: Error messages.
    "muted": "#94a3b8",        # Slate: Secondary text and metadata.
    "text": "#e2e8f0",         # Light Slate: Primary text color.
}

# ASCII Art banner rendered by the Textual launcher (see cli/tui.py).
ASCII_TITLE = r"""
   _____          __                        __  _
  /  _  \  __ ___/  |_  ____   _____ _____ _/  |_(_)____   ____
 /  /_\  \|  |  \   __\/  _ \ /     \\__  \\   __\/  ___\ /    \
/    |    \  |  /|  | (  <_> )  Y Y  \/ __ \|  | |  /_/  >   |  \
\____|__  /____/ |__|  \____/|__|_|  (____  /__| \___  /|___|  /
        \/                         \/     \/    /_____/      \/
"""


LOGGER_NAME = "automation_tools"


def get_logger() -> logging.Logger:
    """The shared logger, without touching the filesystem.

    Modules take this one at import time. Opening the log file is the entry
    point's job (`setup_logger`), so importing a tool to use it as a library
    creates no files and steals nobody's logging config.
    """
    return logging.getLogger(LOGGER_NAME)


def setup_logger(log_file: str = "automation_tools.log", level: int = logging.INFO) -> logging.Logger:
    """Attaches the file handler. Called once, by whatever starts the app.

    The log goes to the user data directory, not next to the source: installed
    with pip there is nothing writable next to the source to begin with. It
    configures our own logger rather than the root one, so a library that logs
    does not end up in our file, and calling it twice does not double every line.
    """
    from automation_tools.core.config import user_data_dir

    logger = logging.getLogger(LOGGER_NAME)
    logger.setLevel(level)
    if any(isinstance(h, logging.FileHandler) for h in logger.handlers):
        return logger

    log_path = os.path.join(user_data_dir(), log_file)
    try:
        handler = logging.FileHandler(log_path, encoding="utf-8")
    except OSError:
        # A read-only home is not a reason to refuse to run.
        return logger
    handler.setFormatter(logging.Formatter(
        "%(asctime)s [%(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"))
    logger.addHandler(handler)
    return logger


def _gradient_text(text: str, start: str, end: str) -> Text:
    """Creates a vertical color gradient effect for ASCII art.
    Interpolates between two hex colors across lines.
    """
    from rich.color import Color
    from rich.color_triplet import ColorTriplet

    lines = text.strip("\n").splitlines()
    if not lines:
        return Text(text)

    def _parse(hex_color: str) -> ColorTriplet:
        c = Color.parse(hex_color).triplet
        return c if c else ColorTriplet(255, 255, 255)

    a, b = _parse(start), _parse(end)
    out = Text()
    n = max(len(lines) - 1, 1)
    for i, line in enumerate(lines):
        t = i / n
        r = int(a.red + (b.red - a.red) * t)
        g = int(a.green + (b.green - a.green) * t)
        bl = int(a.blue + (b.blue - a.blue) * t)
        out.append(line + "\n", style=f"bold #{r:02x}{g:02x}{bl:02x}")
    return out


def print_error(msg: str) -> None:
    """Displays an error message with a consistent style."""
    console.print(f"[bold {PALETTE['danger']}]✗ Error:[/] {msg}")


def print_success(msg: str) -> None:
    """Displays a success message with a consistent style."""
    console.print(f"[bold {PALETTE['success']}]✓ Success:[/] {msg}")


def print_warning(msg: str) -> None:
    """Displays a warning message with a consistent style."""
    console.print(f"[bold {PALETTE['warning']}]⚠ Warning:[/] {msg}")


def print_step(msg: str) -> None:
    """Displays a progress step indicator."""
    console.print(f"[bold {PALETTE['accent']}]➜[/] {msg}")
