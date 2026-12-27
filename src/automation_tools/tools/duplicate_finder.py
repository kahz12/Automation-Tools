from collections import defaultdict
import hashlib
import os
from typing import Dict, List, Optional

from automation_tools.core import cancel, fs, prompt
from automation_tools.core.cli import ArgumentParser, run_cli
from automation_tools.core.fs import human_size
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.report import export_rows
from automation_tools.core.result import ToolResult, record_result

# Default directory and file patterns to exclude from the scan
DEFAULT_EXCLUDES = [".git", "node_modules", "__pycache__", "venv", ".venv", ".cache"]


def hash_file(filepath: str, chunk_size: int = 8192) -> Optional[str]:
    """MD5 of a file, read in chunks. None if it cannot be read."""
    # MD5 only fingerprints file contents to spot duplicates; it protects nothing.
    hasher = hashlib.md5(usedforsecurity=False)
    try:
        with open(filepath, 'rb') as f:
            for chunk in iter(lambda: f.read(chunk_size), b""):
                cancel.check()
                hasher.update(chunk)
        return hasher.hexdigest()
    except OSError as e:
        print_error(f"Error reading {filepath}: {e}")
        return None


def find_duplicates(
    directory: str,
    excludes: Optional[List[str]] = None,
) -> Dict[str, List[str]]:
    """Walks `directory` and returns {md5: [paths]} for the files that appear more than once."""
    patterns = list(DEFAULT_EXCLUDES) + list(excludes or [])
    print_step(f"Searching for duplicates in: [bold]{directory}[/bold]...")
    if patterns:
        console.print(f"[dim]Excluding: {', '.join(patterns)}[/dim]")

    hashes: Dict[str, List[str]] = defaultdict(list)
    # Files with different sizes cannot have identical bytes. Grouping first
    # avoids reading every large unique file just to discover it has no match.
    candidates: Dict[int, List[str]] = defaultdict(list)
    symlinks: List[str] = []

    for filepath in fs.walk_files(directory, excludes=patterns, include_symlinks=True):
        if os.path.islink(filepath):
            # Reported, never hashed: two names for one file are not copies.
            symlinks.append(filepath)
            continue
        try:
            candidates[os.path.getsize(filepath)].append(filepath)
        except OSError as e:
            print_error(f"Error reading {filepath}: {e}")

    for same_size in candidates.values():
        if len(same_size) < 2:
            continue
        for filepath in same_size:
            file_hash = hash_file(filepath)
            if file_hash:
                hashes[file_hash].append(filepath)

    if symlinks:
        console.print(f"[dim]🔗 Omitted {len(symlinks)} symlinks (not hashed).[/dim]")
        for link in symlinks[:10]:
            console.print(f"[dim]   → {link}[/dim]")
        if len(symlinks) > 10:
            console.print(f"[dim]   ... and {len(symlinks) - 10} more[/dim]")

    # Return only groups with more than one file (actual duplicates)
    return {h: paths for h, paths in hashes.items() if len(paths) > 1}


def _safe_mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return float("inf")


def _duplicate_rows(duplicates: Dict[str, List[str]]):
    for digest, paths in duplicates.items():
        # Oldest first, so the original is the one that keeps its role.
        for index, path in enumerate(sorted(paths, key=_safe_mtime)):
            try:
                size = os.path.getsize(path)
            except OSError:
                size = 0
            yield [digest, size, "original" if index == 0 else "duplicate", path]


def _export_duplicates(duplicates: Dict[str, List[str]], out_path: str) -> bool:
    """Writes the duplicate report to `out_path` as CSV."""
    return export_rows(out_path, ["hash", "size_bytes", "role", "path"],
                       _duplicate_rows(duplicates))


def run_duplicate_finder(
    directory: str,
    auto_delete: bool = False,
    excludes: Optional[List[str]] = None,
    export_path: Optional[str] = None,
) -> bool:
    """Finds duplicates under `directory`, optionally exporting a CSV or deleting them."""
    if not os.path.isdir(directory):
        print_error(f"The directory '{directory}' does not exist.")
        return False

    duplicates = find_duplicates(directory, excludes=excludes)

    if not duplicates:
        print_success("No duplicate files found.")
        return True

    total_wasted_bytes = 0
    console.print(f"\n[bold yellow]Found {len(duplicates)} groups of duplicates![/bold yellow]\n")

    for h, paths in duplicates.items():
        # Sort by modification time (oldest first)
        paths.sort(key=_safe_mtime)

        console.print(f"[cyan]Hash Group: {h[:8]}...[/cyan]")
        console.print(f"  [green](Original)[/green] {paths[0]}")

        try:
            file_size = os.path.getsize(paths[0])
        except OSError:
            file_size = 0
        total_wasted_bytes += file_size * (len(paths) - 1)

        for p in paths[1:]:
            console.print(f"  [red](Copy)[/red]    {p}")
        console.print()

    console.print(f"Recoverable space: [bold green]{human_size(total_wasted_bytes)}[/bold green]\n")

    export_ok = True
    if export_path:
        export_ok = _export_duplicates(duplicates, export_path)

    # default=False matters in the TUI: the modal focuses whichever button the
    # default names, and this one wipes files, so it must not open with Yes
    # under the cursor.
    confirm = auto_delete or prompt.confirm(
        "Do you want to delete all copies (keeping the original in each group)?",
        default=False,
    )

    delete_ok = True
    deleted = 0
    if confirm:
        for h, paths in duplicates.items():
            # Skip the first one (original), delete the rest
            for p in paths[1:]:
                cancel.check()
                try:
                    os.remove(p)
                    deleted += 1
                    console.print(f"[dim]Deleted: {p}[/dim]")
                except OSError as e:
                    print_error(f"Error deleting {p}: {e}")
                    delete_ok = False

        print_success(f"Process completed! {deleted} files were deleted.")
    else:
        print_warning("No files were deleted.")

    ok = export_ok and delete_ok
    record_result(ToolResult(
        ok=ok,
        data={
            "groups": len(duplicates),
            "wasted_bytes": total_wasted_bytes,
            "deleted": deleted,
        },
        files=[export_path] if export_path else [],
    ))
    return ok


def main() -> None:
    """Main entry point for the duplicate finder CLI."""
    parser = ArgumentParser(description="Duplicate File Finder")
    parser.add_argument("directory", help="Directory to scan")
    parser.add_argument("--delete", action="store_true", help="Automatically delete duplicates")
    parser.add_argument("-y", "--yes", action="store_true", help="Approve deletion confirmation without prompting")
    parser.add_argument(
        "--exclude",
        help="Comma-separated glob patterns to exclude (e.g.: '*.tmp,backup_*')",
    )
    parser.add_argument("--export", help="Export a CSV report of duplicates")
    args = parser.parse_args()

    excludes = [p.strip() for p in args.exclude.split(",")] if args.exclude else None

    def _run() -> bool:
        with prompt.auto_yes(args.yes):
            return run_duplicate_finder(
                args.directory, args.delete, excludes=excludes, export_path=args.export,
            )

    run_cli(_run)


if __name__ == "__main__":
    main()
