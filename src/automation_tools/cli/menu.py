from __future__ import annotations

from contextlib import suppress
import difflib
import json
import sys
from typing import List, Optional

from automation_tools.core.config import load_environment, state_path
from automation_tools.core.fs import atomic_write
from automation_tools.core.logger import console, print_error, setup_logger
from automation_tools.core.registry import (
    TOOLS_BY_SLUG,
    get_tool,
    menu_entries,
    missing_extra_message,
)

# Resolved lazily so importing this module touches nothing on disk.
# Tests may override this attribute directly with a path string.
HISTORY_FILE: Optional[str] = None
HISTORY_MAX = 5


def _history_file() -> str:
    return HISTORY_FILE or state_path(".menu_history.json")


def _load_history() -> List[str]:
    try:
        with open(_history_file(), encoding="utf-8") as f:
            history = json.load(f)
    except (OSError, ValueError):  # missing, unreadable or not JSON
        return []
    # Valid JSON is not necessarily our JSON, and anything else here would
    # stop the menu from opening at all.
    if not isinstance(history, list):
        return []
    return [name for name in history if isinstance(name, str)]


def _save_history(names: List[str]) -> None:
    # History is a convenience: failing to save it must not break the menu.
    with (
        suppress(OSError),
        atomic_write(_history_file(), mode="w", encoding="utf-8", fsync=False, create_parents=True) as f,
    ):
        json.dump(names[:HISTORY_MAX], f)


def _record_use(name: str) -> None:
    history = [name, *(n for n in _load_history() if n != name)]
    _save_history(history)


# Derived from `core.registry.TOOLS` so CLI, TUI, and menu stay in sync.
MENU_ENTRIES = menu_entries()


def main_menu(argv: Optional[List[str]] = None) -> None:
    """Opens the interactive dashboard, optionally deep-linking straight to a tool."""
    args = list(sys.argv[1:] if argv is None else argv)
    initial_tool: Optional[str] = None

    if args:
        first = args[0]
        if first in ("-h", "--help"):
            console.print("[bold #22d3ee]automation-tools [tool][/]")
            console.print("Launch the interactive dashboard, or jump directly to a tool screen.")
            console.print("[dim]Examples: automation-tools  ·  automation-tools vault  ·  automation-tools --list[/dim]")
            raise SystemExit(0)
        if first in ("-l", "--list"):
            for slug in sorted(TOOLS_BY_SLUG):
                console.print(f"  {slug}")
            raise SystemExit(0)
        spec = get_tool(first)
        if spec is None:
            print_error(f"Unknown tool '{first}'.")
            close = difflib.get_close_matches(first, sorted(TOOLS_BY_SLUG), n=3)
            if close:
                console.print(f"[dim]Did you mean: {', '.join(close)}?[/dim]")
            raise SystemExit(2)
        initial_tool = spec.slug

    setup_logger()
    load_environment()
    try:
        from automation_tools.cli.tui import AutomationApp
    except ModuleNotFoundError as exc:
        print_error(missing_extra_message("tui", exc.name))
        raise SystemExit(1) from None

    with suppress(KeyboardInterrupt):
        AutomationApp(
            MENU_ENTRIES,
            _load_history(),
            record_use=_record_use,
            initial_tool=initial_tool,
        ).run()
    console.print()
    console.print("[bold #a78bfa]See you later![/] 👋")


if __name__ == "__main__":
    main_menu()
