from __future__ import annotations

from contextlib import suppress
from datetime import datetime
import json
import os
import shutil
from typing import Dict, List, Optional

from automation_tools.core import cancel, fs
from automation_tools.core.cli import ArgumentParser, run_cli
from automation_tools.core.config import get_downloads_folder, state_path
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.result import ToolResult, record_result

# Category → the extensions that go into it. The keys are the folder names
# created inside Downloads, so they are user data on disk: renaming one would
# start a new folder next to the existing one instead of reusing it.
CATEGORIES = {
    'Imágenes': ['.jpg', '.jpeg', '.png', '.gif', '.bmp', '.tiff', '.webp'],  # Images
    'Documentos': ['.pdf', '.doc', '.docx', '.txt', '.xls', '.xlsx', '.ppt', '.pptx', '.odt', '.ods', '.odp'],  # Documents
    'Videos': ['.mp4', '.mov', '.avi', '.mkv', '.flv', '.wmv'],  # Videos
    'Audio': ['.mp3', '.wav', '.aac', '.flac', '.ogg'],  # Audio
    'Comprimidos': ['.zip', '.rar', '.7z', '.tar', '.gz'],  # Compressed/Archives
    'Ejecutables': ['.exe', '.dmg', '.app', '.deb', '.rpm', '.appimage', '.apk'],  # Executables (lowercase: lookups lowercase the extension)
    'Programación': ['.py', '.js', '.html', '.css', '.json', '.xml', '.java', '.c', '.cpp', '.ts', '.go', '.rs', '.md'],  # Code/Dev
    'Otros': []  # Others
}

# Resolved lazily so importing this module touches nothing on disk.
# Tests may still monkeypatch `organizer.HISTORY_DIR`.
HISTORY_DIR: Optional[str] = None


def _history_dir() -> str:
    return HISTORY_DIR or state_path(".organizer_history")


def create_directories_if_not_exist(downloads_path: str) -> None:
    """Creates the category folders under `downloads_path` if they are missing."""
    for category in CATEGORIES:
        category_path = os.path.join(downloads_path, category)
        if not os.path.exists(category_path):
            os.makedirs(category_path)
            console.print(f"[dim]Folder created: {category_path}[/dim]")


def get_target_category(filename: str) -> str:
    """Category folder a file belongs to, from its extension."""
    file_extension = os.path.splitext(filename)[1].lower()
    for category, extensions in CATEGORIES.items():
        if file_extension in extensions:
            return category
    return 'Otros'


def _resolve_collision(dst: str, policy: str) -> Optional[str]:
    """Applies the collision `policy` ("skip", "overwrite" or "rename"). None means skip the move."""
    return fs.unique_path(dst, policy=policy)


def _save_history(moves: List[Dict[str, str]], root_path: str) -> Optional[str]:
    """Writes the moves atomically to a JSON file so the run can be undone later."""
    if not moves:
        return None
    hdir = _history_dir()
    os.makedirs(hdir, exist_ok=True)
    # Include microseconds so two quick runs cannot overwrite each other's
    # undo history file.
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    history_path = os.path.join(hdir, f"organize_{stamp}.json")
    payload = {
        "timestamp": stamp,
        "root": root_path,
        "moves": moves,
    }
    with fs.atomic_write(history_path, mode="w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)
    return history_path


def run_download_organizer(
    collision_policy: str = "rename",
    directory: Optional[str] = None,
) -> bool:
    """Sorts ``directory`` (default: the system Downloads folder) into category subfolders.

    Returns True only if nothing that should have moved failed to.
    """
    downloads_path = directory or get_downloads_folder()

    print_step(f"Organizing folder: [bold]{downloads_path}[/bold]")

    if not os.path.isdir(downloads_path):
        print_error(f"The folder '{downloads_path}' does not exist or is not a directory.")
        record_result(ToolResult(ok=False, error=f"Folder '{downloads_path}' does not exist."))
        return False

    create_directories_if_not_exist(downloads_path)

    moved_count = 0
    skipped_count = 0
    failed_count = 0
    moves: List[Dict[str, str]] = []

    try:
        for filename in sorted(os.listdir(downloads_path)):
            cancel.check()
            source_path = os.path.join(downloads_path, filename)

            # Skip directories and symlinks so recursive trees or relative links are untouched.
            if os.path.isdir(source_path) or os.path.islink(source_path):
                continue

            category = get_target_category(filename)
            raw_dst = os.path.join(downloads_path, category, filename)
            final_dst = _resolve_collision(raw_dst, collision_policy)

            if final_dst is None:
                console.print(f"[yellow]Skipped (already exists):[/yellow] '{filename}'")
                skipped_count += 1
                continue

            try:
                shutil.move(source_path, final_dst)
                renamed = " [dim](renamed)[/dim]" if final_dst != raw_dst else ""
                console.print(f"Moved: '{filename}' to '[green]{category}[/green]'{renamed}")
                moves.append({"from": source_path, "to": final_dst})
                moved_count += 1
            except OSError as e:
                print_error(f"Error moving '{filename}': {e}")
                failed_count += 1
    finally:
        # In a finally because a run stopped halfway, by Cancel or by Ctrl+C,
        # is exactly the one somebody will want to undo.
        history_path = _save_history(moves, downloads_path)
        if history_path:
            console.print(f"[dim]📝 History: {history_path}[/dim]")
            console.print("[dim]   To revert: atools organizer --undo, or Undo in the menu.[/dim]")

    print_success(f"Files moved: {moved_count}. Skipped: {skipped_count}.")
    ok = failed_count == 0
    record_result(ToolResult(
        ok=ok,
        data={
            "directory": downloads_path,
            "moved": moved_count,
            "skipped": skipped_count,
            "failed": failed_count,
            "moves": moves,
        },
        files=[m["to"] for m in moves],
    ))
    return ok


def list_history() -> List[str]:
    """History files, newest first."""
    hdir = _history_dir()
    if not os.path.isdir(hdir):
        return []
    files = [os.path.join(hdir, f) for f in os.listdir(hdir) if f.endswith(".json")]
    files.sort(key=os.path.getmtime, reverse=True)
    return files


def undo_from_file(history_path: str) -> bool:
    """Puts every file recorded in a history file back where it came from.

    Returns True only if all of them made it back.
    """
    try:
        with open(history_path, "r", encoding="utf-8") as f:
            payload = json.load(f)
    except FileNotFoundError:
        print_error(f"History file not found: {history_path}")
        return False
    except (OSError, ValueError) as e:
        print_error(f"Corrupt history file: {e}")
        return False

    if not isinstance(payload, dict):
        print_error("Corrupt history file: unexpected structure")
        return False

    moves = payload.get("moves", [])
    if not moves:
        print_warning("History contains no moves.")
        return True

    print_step(f"Reverting {len(moves)} movement(s) from {payload.get('timestamp', '?')}...")

    reverted = 0
    # Revert in reverse order to ensure consistency
    for m in reversed(moves):
        cancel.check()
        src, dst = m["to"], m["from"]
        if not os.path.exists(src):
            console.print(f"[yellow]Not found:[/yellow] {src}")
            continue
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            if os.path.exists(dst):
                console.print(f"[yellow]Destination already exists, skipping:[/yellow] {dst}")
                continue
            shutil.move(src, dst)
            reverted += 1
        except OSError as e:
            print_error(f"Error reverting {src}: {e}")

    if reverted == len(moves):
        with suppress(OSError):
            os.remove(history_path)
    print_success(f"Successfully reverted {reverted}/{len(moves)} movements.")
    record_result(ToolResult(
        ok=reverted == len(moves),
        data={"action": "undo", "reverted": reverted, "total": len(moves)},
    ))
    return reverted == len(moves)


def undo_last() -> bool:
    """Reverts the most recent valid reorganization run, skipping corrupt entries."""
    files = list_history()
    if not files:
        print_warning("No history found to revert.")
        return True
    for candidate in files:
        try:
            with open(candidate, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            if not isinstance(payload, dict) or "moves" not in payload:
                raise ValueError("missing moves list")
        except (OSError, ValueError) as e:
            print_warning(f"Skipping unreadable history file '{os.path.basename(candidate)}': {e}")
            continue
        return undo_from_file(candidate)
    print_error("No valid history file could be read.")
    return False


def main() -> None:
    """Main entry point for the organizer tool."""
    parser = ArgumentParser(description="Sort Downloads (or a chosen directory) into category subfolders.")
    parser.add_argument("--dir", help="Directory to organize (default: system Downloads folder).")
    parser.add_argument("--policy", choices=["rename", "skip", "overwrite"], default="rename",
                        help="What to do when a file of that name is already there (default: rename).")
    parser.add_argument("--undo", action="store_true", help="Put the files from the last run back.")
    parser.add_argument("--historial", action="store_true", help="List available undo history files.")
    args = parser.parse_args()

    def _run() -> bool:
        if args.historial:
            history = list_history()
            if not history:
                print_warning("No history found.")
            else:
                for entry in history:
                    console.print(f"  • {entry}")
            record_result(ToolResult(ok=True, data={"history": history}, files=history))
            return True
        if args.undo:
            return undo_last()
        return run_download_organizer(args.policy, directory=args.dir)

    run_cli(_run)


if __name__ == "__main__":
    main()
