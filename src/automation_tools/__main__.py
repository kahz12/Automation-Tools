"""Allows launching the toolkit via ``python -m automation_tools``.

With arguments, forwards directly to ``atools`` (``cli.dispatch.main``); with
no arguments, opens the interactive dashboard (``cli.menu.main_menu``).
"""
from __future__ import annotations

import sys


def main() -> None:
    if len(sys.argv) > 1:
        from automation_tools.cli.dispatch import main as dispatch_main
        dispatch_main(sys.argv[1:])
    else:
        from automation_tools.cli.menu import main_menu
        main_menu()


if __name__ == "__main__":
    main()
