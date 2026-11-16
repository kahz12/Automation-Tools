import json

from automation_tools.core.logger import console, setup_logger
from automation_tools.core.config import load_environment, state_path
from automation_tools.cli.tui import AutomationApp
from contextlib import suppress

HISTORY_FILE = state_path(".menu_history.json")
HISTORY_MAX = 5


def _load_history() -> list:
    try:
        with open(HISTORY_FILE, "r", encoding="utf-8") as f:
            history = json.load(f)
    except (OSError, ValueError):  # missing, unreadable or not JSON
        return []
    # Valid JSON is not necessarily our JSON, and anything else here would
    # stop the menu from opening at all.
    if not isinstance(history, list):
        return []
    return [name for name in history if isinstance(name, str)]


def _save_history(names: list) -> None:
    # History is a convenience: failing to save it must not break the menu.
    with suppress(OSError):
        with open(HISTORY_FILE, "w", encoding="utf-8") as f:
            json.dump(names[:HISTORY_MAX], f)


def _record_use(name: str) -> None:
    history = [name, *(n for n in _load_history() if n != name)]
    _save_history(history)


# Each entry: (label, None). The action comes from SCREEN_MAP in screens.py.
MENU_ENTRIES = [
    ("📂  Files", [
        ("✂️   Massive Renamer",    None),
        ("📦  Organize Downloads",  None),
        ("🧬  Duplicate Detector",  None),
        ("👯  Similar Photos",      None),
        ("🧹  Space Cleaner",       None),
        ("💾  Archiver",            None),
        ("🔍  Log Analyzer",        None),
    ]),
    ("🔄  Conversion", [
        ("🖼️   Image Converter",    None),
        ("🪄  Image Processor",     None),
        ("📄  Convert to PDF",      None),
        ("📑  PDF Toolkit",         None),
    ]),
    ("🧠  AI", [
        ("📝  Document Summarizer", None),
        ("🌐  File Translator",     None),
        ("📘  README Generator",    None),
        ("🔡  Image OCR",           None),
        ("🎤  A/V Transcriber",      None),
    ]),
    ("🌐  Web & Multimedia", [
        ("💰  Price Monitor",       None),
        ("📺  YouTube Downloader",  None),
        ("📸  Instagram Downloader", None),
        ("📰  Web Clipper",         None),
    ]),
    ("🔧  Utilities", [
        ("🔎  Metadata Extractor",  None),
        ("🔐  Password Manager",    None),
        ("🔒  Encryption Vault",    None),
        ("🧾  Integrity Checker",   None),
        ("⚙️  Dotenv Manager",      None),
        ("🔬  File Type Check",     None),
        ("🎼  FLAC Authenticity",    None),
    ]),
]


def main_menu() -> None:
    """Opens the interactive menu and says goodbye on exit."""
    setup_logger()
    load_environment()
    with suppress(KeyboardInterrupt):
        AutomationApp(MENU_ENTRIES, _load_history(), record_use=_record_use).run()
    console.print()
    console.print("[bold #a78bfa]See you later![/] 👋")


if __name__ == "__main__":
    main_menu()
