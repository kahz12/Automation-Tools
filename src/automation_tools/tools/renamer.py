from contextlib import suppress
import datetime
import json
import os
import re
from typing import Dict, List, Optional, Set, Tuple

from automation_tools.core import cancel, fs, prompt
from automation_tools.core.cli import ArgumentParser, run_cli
from automation_tools.core.config import state_path
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.result import ToolResult, record_result

try:
    from PIL import Image, ExifTags
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

_IMAGE_EXTS = frozenset({".jpg", ".jpeg", ".tiff", ".tif", ".png", ".webp", ".heic", ".heif"})

_MODE_ALIASES: Dict[str, str] = {
    "patron": "patron",
    "pattern": "patron",
    "fecha": "fecha",
    "date": "fecha",
    "reemplazo": "reemplazo",
    "replace": "reemplazo",
}

HISTORY_DIR: Optional[str] = None


def _history_dir() -> str:
    return HISTORY_DIR or state_path(".renamer_history")


def _normalize_mode(mode: str) -> str:
    return _MODE_ALIASES.get(mode.strip().lower(), mode)


# Same helper as metadata.read_exif, copied rather than imported so this tool
# does not pull in pypdf just to read a date. Worth hoisting into core/ if a
# third caller ever needs it.
def _read_exif(img: "Image.Image") -> dict:
    """EXIF tags as {tag_id: value}, main IFD merged with the Exif sub-IFD.

    getexif() is the public API and exists on every image class, unlike the
    private _getexif(), which is only defined on JPEG, TIFF and PNG. The
    sub-IFD merge is not optional: cameras write DateTimeOriginal
    there, so reading getexif() alone would find nothing and every photo would
    silently fall back to its mtime.
    """
    try:
        exif = img.getexif()
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception:
        return {}
    tags = dict(exif)
    # An image with no Exif sub-IFD, or a malformed one.
    with suppress(AttributeError, KeyError, ValueError, OSError):
        tags.update(exif.get_ifd(ExifTags.IFD.Exif))
    return tags


def get_file_date(filepath: str) -> datetime.datetime:
    """Original date of a file: EXIF DateTimeOriginal when present, mtime otherwise."""
    date_taken = None
    ext = os.path.splitext(filepath)[1].lower()
    if HAS_PILLOW and ext in _IMAGE_EXTS:
        # Missing or malformed EXIF date: fall back to the file's mtime.
        with suppress(OSError, ValueError, TypeError, KeyError, AttributeError):
            with Image.open(filepath) as img:
                exif = _read_exif(img)
                for tag, value in exif.items():
                    if ExifTags.TAGS.get(tag) == 'DateTimeOriginal':
                        # Parse EXIF date format
                        date_taken = datetime.datetime.strptime(value, '%Y:%m:%d %H:%M:%S')
                        break

    if not date_taken:
        # Fallback to file system modification time
        timestamp = os.path.getmtime(filepath)
        date_taken = datetime.datetime.fromtimestamp(timestamp)
    
    return date_taken


def _build_pattern_regex(pattern: str) -> Optional[re.Pattern]:
    """Builds a regex from a format pattern like 'trip_{:03d}' that captures the numeric index.
    """
    placeholder_re = re.compile(r'\{[^}]*\}')
    if not placeholder_re.search(pattern):
        return None
    parts = placeholder_re.split(pattern)
    escaped = [re.escape(p) for p in parts]
    return re.compile(r'^' + r'(\d+)'.join(escaped) + r'$')


def _split_pattern_files(files: List[str], pattern: str) -> Tuple[List[str], List[str], int]:
    """Splits files into those already matching the pattern and those pending, 
    returning the maximum existing index found.
    """
    regex = _build_pattern_regex(pattern)
    if regex is None:
        return [], files, 0

    matching: List[str] = []
    pending: List[str] = []
    max_index = 0
    for f in files:
        name, _ = os.path.splitext(f)
        m = regex.match(name)
        if m:
            with suppress(ValueError, IndexError):
                max_index = max(max_index, int(m.group(1)))
                matching.append(f)
                continue
        pending.append(f)
    return matching, pending, max_index


def detect_dominant_pattern(
    directory: str,
    ext_filter: Optional[str] = None,
    min_count: int = 2,
) -> Tuple[Optional[str], int, int]:
    """Auto-detects a dominant naming pattern like '<prefix><digits>'.

    Returns (pattern, count, max_index) or (None, 0, 0) if no dominant pattern is found.
    """
    if not os.path.isdir(directory):
        return None, 0, 0

    files = [f for f in os.listdir(directory) if os.path.isfile(os.path.join(directory, f))]
    if ext_filter:
        files = [f for f in files if f.lower().endswith(ext_filter.lower())]

    trailing = re.compile(r'^(.*?)(\d+)$')
    groups: dict = {}
    for f in files:
        name, _ = os.path.splitext(f)
        m = trailing.match(name)
        if not m:
            continue
        prefix, digits = m.group(1), m.group(2)
        key = (prefix, len(digits))
        groups.setdefault(key, []).append(int(digits))

    if not groups:
        return None, 0, 0

    (prefix, width), indices = max(groups.items(), key=lambda kv: len(kv[1]))
    if len(indices) < min_count:
        return None, 0, 0

    pattern = f"{prefix}{{:0{width}d}}" if width > 1 else f"{prefix}{{}}"
    return pattern, len(indices), max(indices)


def generate_new_name(
    filename: str, 
    directory: str,
    mode: str,
    index: int = 0,
    pattern: Optional[str] = None,
    date_format: str = "%Y-%m-%d",
    keep_name: bool = False,
    old_text: Optional[str] = None,
    new_text: str = ""
) -> str:
    """Builds the new filename.

    `mode` is 'patron' (sequence), 'fecha' (date-based) or 'reemplazo' (text replacement).
    """
    name, ext = os.path.splitext(filename)
    
    if mode == 'patron':
        if not pattern:
            return filename
        try:
            new_name = pattern.format(index) + ext
        except ValueError:
             new_name = f"{pattern}_{index:03d}{ext}"
        return new_name

    elif mode == 'fecha':
        filepath = os.path.join(directory, filename)
        date = get_file_date(filepath)
        date_str = date.strftime(date_format)
        
        if keep_name:
            new_name = f"{date_str}_{name}{ext}"
        else:
            new_name = f"{date_str}_{index:03d}{ext}"
        return new_name

    elif mode == 'reemplazo':
        if not old_text:
            return filename
        new_base = name.replace(old_text, new_text)
        return new_base + ext

    return filename


def _auto_version_name(directory: str, desired: str, reserved: set) -> str:
    """Ensures a unique filename by appending a version number (e.g., _1, _2) if needed.
    """
    dst = os.path.join(directory, desired)
    reserved_norm = {os.path.normcase(r) for r in reserved}
    if not os.path.lexists(dst) and os.path.normcase(desired) not in reserved_norm:
        return desired
    base, ext = os.path.splitext(desired)
    i = 1
    while True:
        candidate = f"{base}_{i}{ext}"
        if (
            not os.path.lexists(os.path.join(directory, candidate))
            and os.path.normcase(candidate) not in reserved_norm
        ):
            return candidate
        i += 1


def _plan_renames(
    directory: str,
    desired: List[Tuple[str, str]],
    leaving: Set[str],
    auto_version: bool,
) -> Tuple[List[Tuple[str, str]], List[str]]:
    """Turns (old, wanted) names into the renames to perform, plus notes to show.

    A wanted name is taken when another file in the plan already claimed it,
    or when it exists on disk and is not one of the `leaving` files. Uses
    case-normalized comparisons so case-only renames on Android/macOS/Windows
    do not falsely collide with themselves.
    """
    leaving_norm = {os.path.normcase(name) for name in leaving}
    leaving_lower = {name.lower() for name in leaving}
    plan: List[Tuple[str, str]] = []
    notes: List[str] = []
    reserved: Set[str] = set()
    reserved_norm: Set[str] = set()
    for filename, new_name in desired:
        if new_name == filename:
            continue
        case_only_self = new_name.lower() == filename.lower()
        new_norm = os.path.normcase(new_name)
        on_disk = (
            not case_only_self
            and os.path.lexists(os.path.join(directory, new_name))
            and new_norm not in leaving_norm
            and new_name.lower() not in leaving_lower
        )
        if on_disk or new_norm in reserved_norm:
            if not auto_version:
                notes.append(
                    f"[bold red][!][/bold red] Conflict: '{new_name}' already exists. Skipping '{filename}'."
                )
                continue
            versioned = _auto_version_name(directory, new_name, reserved)
            notes.append(f"[yellow][!][/yellow] '{new_name}' already exists; versioned to '{versioned}'")
            new_name = versioned
            new_norm = os.path.normcase(new_name)
        plan.append((filename, new_name))
        reserved.add(new_name)
        reserved_norm.add(new_norm)
    return plan, notes


def _temporary_name(directory: str, name: str) -> str:
    """A free hidden name to park `name` under while a cycle of renames resolves."""
    index = 0
    while True:
        candidate = f".{name}.renaming{index or ''}"
        if not os.path.lexists(os.path.join(directory, candidate)):
            return candidate
        index += 1


def _apply_renames(directory: str, plan: List[Tuple[str, str]]) -> int:
    """Performs the renames and returns how many succeeded.

    The order never lands a file on a name another file has yet to leave:
    os.rename replaces an existing file without a word on POSIX, so following
    the plan order (IMG_a -> trip_001 before trip_001 -> trip_003) would destroy
    a file. A cycle (a -> b, b -> a) has no safe order and is opened by parking
    one file under a temporary name. A file whose rename fails keeps its name,
    so whatever was meant to take that name is skipped, never written over it.
    """
    def path(name: str) -> str:
        return os.path.join(directory, name)

    pending = list(plan)
    parked: Dict[str, str] = {}  # temporary name -> original name
    held: Set[str] = set()       # names a failed rename left occupied
    applied = 0
    try:
        while pending:
            for step in [s for s in pending if s[1] in held]:
                pending.remove(step)
                print_error(f"Skipped '{parked.get(step[0], step[0])}': '{step[1]}' is still in use.")
            if not pending:
                break
            waiting = {src for src, _ in pending}
            ready = [step for step in pending if step[1] not in waiting]
            if not ready:
                # Only cycles are left; parking one file opens its loop.
                src, dst = pending[0]
                tmp = _temporary_name(directory, src)
                cancel.check()
                try:
                    os.rename(path(src), path(tmp))
                except OSError as e:
                    print_error(f"Error renaming '{parked.get(src, src)}': {e}")
                    held.add(src)
                    pending.pop(0)
                    continue
                parked[tmp] = parked.pop(src, src)
                pending[0] = (tmp, dst)
                continue
            for src, dst in ready:
                cancel.check()
                pending.remove((src, dst))
                original = parked.get(src, src)
                case_only = src.lower() == dst.lower() and src != dst
                if case_only:
                    tmp = _temporary_name(directory, src)
                    try:
                        os.rename(path(src), path(tmp))
                        os.rename(path(tmp), path(dst))
                    except OSError as e:
                        print_error(f"Error renaming '{original}': {e}")
                        if os.path.lexists(path(tmp)) and not os.path.lexists(path(src)):
                            with suppress(OSError):
                                os.rename(path(tmp), path(src))
                        held.add(src)
                        continue
                    parked.pop(src, None)
                    applied += 1
                    continue
                if os.path.lexists(path(dst)):
                    # Planned as free; something else created it since.
                    print_error(f"Skipped '{original}': '{dst}' already exists.")
                    held.add(src)
                    continue
                try:
                    os.rename(path(src), path(dst))
                except OSError as e:
                    print_error(f"Error renaming '{original}': {e}")
                    held.add(src)
                    continue
                parked.pop(src, None)
                applied += 1
    except cancel.Cancelled:
        # Nothing printed per file here, and renames cannot be undone, so
        # this is the only record of where it stopped.
        print_warning(f"Stopped: {applied}/{len(plan)} files had already been renamed.")
        raise
    finally:
        # Never leave a file under a temporary name.
        for tmp, original in parked.items():
            if not os.path.lexists(path(tmp)):
                continue
            if not os.path.lexists(path(original)):
                with suppress(OSError):
                    os.rename(path(tmp), path(original))
            if os.path.lexists(path(tmp)):
                print_warning(f"'{original}' could not be restored and is now '{tmp}'.")
    return applied


def _list_files(directory: str, ext_filter: Optional[str]) -> List[str]:
    """The directory's files, sorted so the numbering is predictable."""
    files = sorted([f for f in os.listdir(directory) if os.path.isfile(os.path.join(directory, f))])
    if ext_filter:
        files = [f for f in files if f.lower().endswith(ext_filter.lower())]
    return files


def _resolve_pattern(directory: str, pattern: Optional[str],
                     ext_filter: Optional[str]) -> Optional[str]:
    """The pattern to number the files with, auto-detected when none was given.

    None, after saying why, when there is none to be found or it cannot be
    formatted with an index.
    """
    if not pattern:
        detected, det_count, det_max = detect_dominant_pattern(directory, ext_filter)
        if not detected:
            print_error(
                "Pattern is required in 'patron' mode. "
                "Tip: use a placeholder like 'photo_{:03d}' (no extension)."
            )
            return None
        console.print(
            f"[dim]No pattern provided. Auto-detected dominant pattern: "
            f"[bold]{detected}[/bold] ({det_count} file(s), max index: {det_max}).[/dim]"
        )
        pattern = detected

    try:
        pattern.format(1)
    except (ValueError, KeyError, IndexError, AttributeError, TypeError):
        print_error(
            f"Invalid pattern: '{pattern}'. "
            "Use a placeholder like 'photo_{:03d}' (no extension)."
        )
        return None
    return pattern


def _skip_sequenced(files: List[str], pattern: str,
                    continue_sequence: Optional[bool]) -> Tuple[List[str], int]:
    """The files to number and the index to start from.

    Files already named after the pattern keep their names and the numbering
    goes on after the highest of them, unless continue_sequence is False.
    """
    matching, pending, max_index = _split_pattern_files(files, pattern)
    if not matching:
        return files, 1
    found = (f"[dim]Detected {len(matching)} file(s) already in sequence "
             f"(max index: {max_index}).")
    if continue_sequence is False:
        console.print(f"{found} Restarting numbering from 1.[/dim]")
        return files, 1
    console.print(f"{found} Continuing from {max_index + 1}.[/dim]")
    return pending, max_index + 1


def _settle_plan(directory: str, desired: List[Tuple[str, str]],
                 auto_version: bool) -> List[Tuple[str, str]]:
    """The renames to perform, after printing the conflicts found on the way."""
    leaving = {src for src, dst in desired if dst != src}
    while True:
        plan, notes = _plan_renames(directory, desired, leaving, auto_version)
        # A file skipped over a conflict keeps its name after all, so that
        # name is not free either. Plan again until nothing changes.
        stayed = leaving - {src for src, _ in plan}
        if not stayed:
            break
        leaving -= stayed
    for note in notes:
        console.print(note)
    return plan


def _show_and_apply(directory: str, plan: List[Tuple[str, str]],
                    apply_changes: bool, preview: bool) -> bool:
    """Prints the plan, then carries it out if asked to (and confirmed, with preview)."""
    for src_name, dst_name in plan:
        console.print(f"'{src_name}' -> '{dst_name}'")

    if not apply_changes:
        console.print("\n[dim]To apply these changes, add --apply (or turn on Apply in the menu).[/dim]")
        return True

    if preview and not prompt.confirm(f"Apply these {len(plan)} renames?", default=True):
        print_warning("Cancelled by user. No changes applied.")
        return True

    applied = _apply_renames(directory, plan)
    print_success(f"Renaming complete. {applied}/{len(plan)} files processed.")
    return applied == len(plan)


def _save_rename_history(directory: str, plan: List[Tuple[str, str]]) -> Optional[str]:
    if not plan:
        return None
    stamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S_%f")
    history_path = os.path.join(_history_dir(), f"rename_{stamp}.json")
    payload = {
        "timestamp": stamp,
        "directory": os.path.abspath(directory),
        "renames": [{"from": src, "to": dst} for src, dst in plan],
    }
    try:
        with fs.atomic_write(history_path, mode="w", encoding="utf-8", fsync=False, create_parents=True) as fh:
            json.dump(payload, fh, indent=2, ensure_ascii=False)
        return history_path
    except OSError:
        return None


def undo_last_rename() -> bool:
    """Reverts the most recent applied batch rename."""
    hdir = _history_dir()
    if not os.path.isdir(hdir):
        print_warning("No rename history found to revert.")
        return True
    entries = sorted(
        (os.path.join(hdir, f) for f in os.listdir(hdir) if f.endswith(".json")),
        key=os.path.getmtime,
        reverse=True,
    )
    if not entries:
        print_warning("No rename history found to revert.")
        return True

    history_path = entries[0]
    try:
        with open(history_path, "r", encoding="utf-8") as fh:
            payload = json.load(fh)
        directory = payload["directory"]
        renames = [(item["to"], item["from"]) for item in reversed(payload.get("renames", []))]
    except (OSError, ValueError, KeyError, TypeError) as e:
        print_error(f"Corrupt rename history file: {e}")
        return False

    if not os.path.isdir(directory):
        print_error(f"Directory '{directory}' no longer exists.")
        return False
    if not renames:
        print_warning("Rename history contains no entries.")
        return True

    applied = _apply_renames(directory, renames)
    if applied == len(renames):
        with suppress(OSError):
            os.remove(history_path)
    print_success(f"Reverted {applied}/{len(renames)} rename(s).")
    record_result(ToolResult(
        ok=applied == len(renames),
        data={"action": "undo", "reverted": applied, "total": len(renames)},
    ))
    return applied == len(renames)


def run_massive_rename(
    directory: str,
    mode: str,
    apply_changes: bool = False,
    ext_filter: Optional[str] = None,
    pattern: Optional[str] = None,
    date_format: str = "%Y-%m-%d",
    keep_name: bool = False,
    old_text: Optional[str] = None,
    new_text: str = "",
    continue_sequence: Optional[bool] = None,
    auto_version: bool = True,
    preview: bool = False,
) -> bool:
    """Renames a batch of files.

    continue_sequence behavior:
        - True  → skip files already in sequence and continue from next index.
        - False → ignore existing sequence and restart numbering from 1.
        - None  → default (equivalent to True).
    """
    mode = _normalize_mode(mode)

    if not os.path.isdir(directory):
        print_error(f"The directory '{directory}' does not exist.")
        return False

    files = _list_files(directory, ext_filter)
    if not files:
        print_warning("No files found to process.")
        return True

    if mode == 'reemplazo' and not old_text:
        print_error("Replace mode needs the text to find (--old-text).")
        return False

    count_start = 1
    if mode == 'patron':
        pattern = _resolve_pattern(directory, pattern, ext_filter)
        if pattern is None:
            return False
        files, count_start = _skip_sequenced(files, pattern, continue_sequence)
        if not files:
            print_warning("No new files to rename — every file already matches the pattern.")
            return True

    print_step(f"Processing {len(files)} files in '{directory}'...")
    print_step(f"Mode: {mode}")

    if not apply_changes:
        console.print("[yellow]DRY-RUN MODE: No real changes will be made.[/yellow]\n")

    desired: List[Tuple[str, str]] = []
    for index, filename in enumerate(files, count_start):
        cancel.check()
        desired.append((filename, generate_new_name(
            filename=filename,
            directory=directory,
            mode=mode,
            index=index,
            pattern=pattern,
            date_format=date_format,
            keep_name=keep_name,
            old_text=old_text,
            new_text=new_text,
        )))

    plan = _settle_plan(directory, desired, auto_version)
    if not plan:
        print_warning("No changes to apply.")
        record_result(ToolResult(ok=True, data={"applied": 0, "planned": 0, "dry_run": not apply_changes}))
        return True
    ok = _show_and_apply(directory, plan, apply_changes, preview)
    if ok and apply_changes:
        if any(os.path.lexists(os.path.join(directory, dst)) for _, dst in plan):
            _save_rename_history(directory, plan)
    record_result(ToolResult(
        ok=ok,
        data={
            "mode": mode,
            "dry_run": not apply_changes,
            "planned": len(plan),
            "renames": [{"from": s, "to": d} for s, d in plan],
        },
        files=[os.path.join(directory, d) for _, d in plan] if apply_changes else [],
    ))
    return ok


def main() -> None:
    """Main entry point for the smart mass renamer CLI."""
    parser = ArgumentParser(description="Smart Mass File Renamer")

    parser.add_argument("directory", nargs="?", help="Target directory")
    parser.add_argument(
        "--mode",
        choices=["patron", "fecha", "reemplazo", "pattern", "date", "replace"],
        help="Rename mode (patron/pattern, fecha/date, reemplazo/replace)",
    )
    parser.add_argument("--ext", help="Filter by extension (e.g., .jpg)")
    parser.add_argument("--aplicar", action="store_true", help="Apply real changes")
    parser.add_argument("--preview", action="store_true", help="Ask for confirmation before applying")
    parser.add_argument("-y", "--yes", action="store_true", help="Skip confirmation prompts")
    parser.add_argument("--undo", action="store_true", help="Undo the most recent applied rename batch")

    parser.add_argument("--pattern", help="New name pattern (e.g., 'trip_{:03d}')")
    parser.add_argument("--date-format", default="%Y-%m-%d", help="Date format (default: YYYY-MM-DD)")
    parser.add_argument("--keep-name", action="store_true", help="Keep original name")
    parser.add_argument("--old-text", help="Text to search for")
    parser.add_argument("--new-text", default="", help="Replacement text")
    seq_group = parser.add_mutually_exclusive_group()
    seq_group.add_argument("--continue-sequence", dest="continue_sequence", action="store_true",
                           help="Continue an existing sequence from next index")
    seq_group.add_argument("--restart-sequence", dest="continue_sequence", action="store_false",
                           help="Ignore existing sequence and restart from 1")
    parser.set_defaults(continue_sequence=None)

    args = parser.parse_args()

    if args.undo:
        run_cli(undo_last_rename)
        return

    if not args.directory or not args.mode:
        parser.error("directory and --mode are required unless --undo is specified")

    def _run() -> bool:
        with prompt.auto_yes(args.yes):
            return run_massive_rename(
                directory=args.directory,
                mode=args.mode,
                apply_changes=args.aplicar,
                ext_filter=args.ext,
                pattern=args.pattern,
                date_format=args.date_format,
                keep_name=args.keep_name,
                old_text=args.old_text,
                new_text=args.new_text,
                continue_sequence=args.continue_sequence,
                preview=args.preview,
            )

    run_cli(_run)

if __name__ == "__main__":
    main()
