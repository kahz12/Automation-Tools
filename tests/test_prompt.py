"""Tests for the confirmation indirection and context-local console redirection.

Tools ask through `prompt.confirm` and `prompt.get_secret`; the TUI and JSON
CLI install handlers via ContextVars so concurrent runs never interfere.
"""
import io

import pytest

from automation_tools.core import logger, prompt


def test_confirm_goes_to_rich_confirm_by_default(monkeypatch):
    seen = {}

    def fake_ask(message, *, default=True, console=None):
        seen["message"], seen["default"] = message, default
        return True

    monkeypatch.setattr(prompt.Confirm, "ask", staticmethod(fake_ask))
    assert prompt.confirm("¿seguro?", default=False) is True
    assert seen == {"message": "¿seguro?", "default": False}


def test_a_backend_takes_over_while_it_is_installed():
    asked = []

    def backend(message, default):
        asked.append((message, default))
        return True

    with prompt.confirm_backend(backend):
        assert prompt.confirm("borro?", default=False) is True
    assert asked == [("borro?", False)]


def test_the_backend_is_removed_even_when_the_block_raises():
    with pytest.raises(RuntimeError), prompt.confirm_backend(lambda m, d: True):
        raise RuntimeError("boom")
    assert prompt.current_backend() is None


def test_backends_nest_and_unwind_in_order():
    called = []
    with prompt.confirm_backend(lambda m, d: called.append("outer") or True):
        with prompt.confirm_backend(lambda m, d: called.append("inner") or True):
            prompt.confirm("x")
        prompt.confirm("x")
    assert called == ["inner", "outer"]


def test_auto_yes_approves_confirmations_even_with_decline_backend():
    with prompt.confirm_backend(lambda m, d: False), prompt.auto_yes(True):
        assert prompt.confirm("Delete everything?", default=False) is True
    assert prompt.is_auto_yes() is False


def test_secret_backend_overrides_get_secret():
    with prompt.secret_backend(lambda msg: "top-secret"):
        assert prompt.get_secret("Password: ") == "top-secret"


# ── console redirection ─────────────────────────────────────────────────────
def test_redirect_console_captures_what_the_tools_print():
    sink = io.StringIO()
    with logger.redirect_console(sink, width=40):
        logger.print_success("hola")
    assert "hola" in sink.getvalue()


def test_redirect_console_puts_the_console_back():
    """The tools hold the console object itself; redirection stays context-local."""
    before = (logger.console.file, logger.console.width, logger.console.is_terminal)
    with logger.redirect_console(io.StringIO()):
        assert logger.console.width == 100
        assert logger.console.is_terminal is True
        assert logger.console.legacy_windows is False
    assert (logger.console.file, logger.console.width, logger.console.is_terminal) == before


def test_the_console_is_restored_even_when_the_tool_blows_up():
    original = logger.console.file
    with pytest.raises(ValueError), logger.redirect_console(io.StringIO()):
        raise ValueError("boom")
    assert logger.console.file is original


def test_nobody_to_answer_is_a_no_even_when_the_default_is_yes(monkeypatch):
    """Under cron or with stdin from /dev/null, Rich Confirm raises EOFError."""

    def no_terminal(*_args, **_kwargs):
        raise EOFError

    monkeypatch.setattr(prompt.Confirm, "ask", staticmethod(no_terminal))
    assert prompt.confirm("Apply these renames?", default=True) is False
