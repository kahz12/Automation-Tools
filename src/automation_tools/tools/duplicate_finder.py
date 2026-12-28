from collections import defaultdict
import hashlib
import os
from typing import Dict, List, Optional, Tuple

from automation_tools.core import cancel, fs, parallel, prompt
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.fs import human_size
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.report import export_rows
from automation_tools.core.result import ToolResult, record_result

# Default directory and file patterns to exclude from the scan
DEFAULT_EXCLUDES = [".git", "node_modules", "__pycache__", "venv", ".venv", ".cache"]

_QUICK_SAMPLE_BYTES = 65536


def _quick_hash(filepath: str, size: int) -> Optional[str]:
    """Fast head+tail fingerprint to filter out non-matching same-size large files."""
    hasher = hashlib.md5(usedforsecurity=False)
    try:
        with open(filepath, "rb") as f:
            cancel.check()
            hasher.update(f.read(_QUICK_SAMPLE_BYTES))
            if size > _QUICK_SAMPLE_BYTES * 2:
                f.seek(size - _QUICK_SAMPLE_BYTES)
                cancel.check()
                hasher.update(f.read(_QUICK_SAMPLE_BYTES))
        return hasher.hexdigest()
    except OSError as e:
        print_error(f"Error reading {filepath}: {e}")
        return None


def hash_file(filepath: str, chunk_size: int = 131072) -> Optional[str]:
    """MD5 of a file, read in 128 KiB streaming chunks. None if it cannot be read."""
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
    *,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> Dict[str, List[str]]:
    """Walks `directory` and returns {md5: [paths]} for the files that appear more than once.

    Uses a 3-stage pipeline (file size → 64 KiB head+tail quick-hash → full MD5)
    so same-sized multi-GB files with differing headers are eliminated without
    reading them end to end.
    """
    patterns = list(DEFAULT_EXCLUDES) + list(excludes or [])
    print_step(f"Searching for duplicates in: [bold]{directory}[/bold]...")
    if patterns:
        console.print(f"[dim]Excluding: {', '.join(patterns)}[/dim]")

    hashes: Dict[str, List[str]] = defaultdict(list)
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

    # Pre-hash only the first and last 64 KiB of larger size-matched files so
    # files with identical byte counts but distinct content are eliminated
    # before reading them in full.
    to_full_hash: List[str] = []
    for size, same_size in candidates.items():
        if len(same_size) < 2:
            continue
        if size <= _QUICK_SAMPLE_BYTES * 2:
            to_full_hash.extend(same_size)
            continue
        quick_groups: Dict[str, List[str]] = defaultdict(list)

        def _quick_one(fp: str, sz: int = size) -> Tuple[str, Optional[str]]:
            return fp, _quick_hash(fp, sz)

        quick_results = parallel.map_concurrent(
            same_size,
            _quick_one,
            workers=workers,
        )
        for fp, qh in quick_results:
            if qh:
                quick_groups[qh].append(fp)
        for group in quick_groups.values():
            if len(group) >= 2:
                to_full_hash.extend(group)

    # Compute full streaming digests only for candidates that survived size and
    # boundary-sample grouping.
    def _hash_one(fp: str) -> Tuple[str, Optional[str]]:
        return fp, hash_file(fp)

    for fp, digest in parallel.map_concurrent(
        to_full_hash,
        _hash_one,
        workers=workers,
        progress_callback=progress_callback,
        label="Hashing candidates",
    ):
        if digest:
            hashes[digest].append(fp)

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
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Finds duplicates under `directory`, optionally exporting a CSV or deleting them."""
    if not os.path.isdir(directory):
        print_error(f"The directory '{directory}' does not exist.")
        return False

    duplicates = find_duplicates(
        directory, excludes=excludes, workers=workers, progress_callback=progress_callback,
    )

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
        for paths in duplicates.values():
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
    parser.add_argument("--workers", type=int_range(1, 16), default=1,
                        help="Parallel hashing workers (default: 1)")
    args = parser.parse_args()

    excludes = [p.strip() for p in args.exclude.split(",")] if args.exclude else None

    def _run() -> bool:
        with prompt.auto_yes(args.yes):
            return run_duplicate_finder(
                args.directory, args.delete, excludes=excludes,
                export_path=args.export, workers=args.workers,
            )

    run_cli(_run)


if __name__ == "__main__":
    main()
