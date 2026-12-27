"""Frontend-agnostic interactive confirmations and secret prompts.

On the command line, confirmations use ``rich.prompt.Confirm`` (no ``questionary``
or ``prompt_toolkit`` dependency). Inside the TUI or ``atools --json``,
``confirm_backend`` and ``secret_backend`` route prompts through context-local
handlers via ``ContextVar`` so concurrent runs never interfere and non-interactive
runs never hang on ``/dev/tty``.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import getpass
import sys
from typing import Callable, Iterator, Optional

from rich.prompt import Confirm

from automation_tools.core.logger import console, print_error

ConfirmFn = Callable[[str, bool], bool]
SecretFn = Callable[[str], Optional[str]]

_confirm_backend_var: ContextVar[Optional[ConfirmFn]] = ContextVar(
    "atools_confirm_backend", default=None
)
_secret_backend_var: ContextVar[Optional[SecretFn]] = ContextVar(
    "atools_secret_backend", default=None
)
_auto_yes_var: ContextVar[bool] = ContextVar("atools_auto_yes", default=False)


def current_backend() -> Optional[ConfirmFn]:
    """The active confirmation handler in this context, or None."""
    return _confirm_backend_var.get()


def is_auto_yes() -> bool:
    """Whether ``--yes`` auto-confirmation is enabled in this context."""
    return _auto_yes_var.get()


def confirm(message: str, default: bool = False) -> bool:
    """Asks a yes/no question through whichever front end is running.

    ``default`` is what the user gets by pressing Enter, and it is also the
    button the TUI modal opens with, so anything destructive passes False.
    When ``auto_yes(True)`` is active, returns True immediately.
    """
    if _auto_yes_var.get():
        return True
    backend = _confirm_backend_var.get()
    if backend is not None:
        return bool(backend(message, default))
    try:
        return bool(Confirm.ask(message, default=default, console=console))
    except (EOFError, KeyboardInterrupt, OSError):
        # Nobody there to answer: cron, CI, stdin from /dev/null. A question
        # that was never answered is a no, whatever `default` says.
        return False


def get_secret(
    message: str,
    *,
    non_interactive_hint: str = (
        "Cannot prompt for a secret in non-interactive mode; pass an explicit "
        "option, --password-file, or environment variable."
    ),
) -> Optional[str]:
    """Prompts for a hidden secret without hanging in non-interactive runs."""
    backend = _secret_backend_var.get()
    if backend is not None:
        return backend(message)
    if not getattr(sys.stdin, "isatty", lambda: False)():
        print_error(non_interactive_hint)
        return None
    try:
        return getpass.getpass(message)
    except (EOFError, KeyboardInterrupt, OSError):
        return None


@contextmanager
def confirm_backend(handler: ConfirmFn) -> Iterator[None]:
    """Routes confirmations through ``handler`` while the block runs."""
    token = _confirm_backend_var.set(handler)
    try:
        yield
    finally:
        _confirm_backend_var.reset(token)


@contextmanager
def secret_backend(handler: SecretFn) -> Iterator[None]:
    """Routes secret prompts through ``handler`` while the block runs."""
    token = _secret_backend_var.set(handler)
    try:
        yield
    finally:
        _secret_backend_var.reset(token)


@contextmanager
def auto_yes(enabled: bool = True) -> Iterator[None]:
    """Automatically approves ``confirm()`` calls while ``enabled`` is True."""
    token = _auto_yes_var.set(bool(enabled))
    try:
        yield
    finally:
        _auto_yes_var.reset(token)


__all__ = [
    "Confirm",
    "ConfirmFn",
    "SecretFn",
    "auto_yes",
    "confirm",
    "confirm_backend",
    "current_backend",
    "get_secret",
    "is_auto_yes",
    "secret_backend",
]
