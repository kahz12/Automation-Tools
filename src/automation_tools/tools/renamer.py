from contextlib import suppress
import os
import re
import datetime
from automation_tools.core import cancel
from automation_tools.core.cli import ArgumentParser, exit_code
from typing import Optional, List, Tuple

from automation_tools.core import prompt
from automation_tools.core.logger import console, print_error, print_success, print_warning, print_step

try:
    from PIL import Image, ExifTags
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False


# Same helper as metadata.read_exif, copied rather than imported so this tool
# does not pull in pypdf just to read a date. Worth hoisting into core/ if a
# third caller ever needs it.
def _read_exif(img: "Image.Image") -> dict:
    """EXIF tags as {tag_id: value}, main IFD merged with the Exif sub-IFD.

    getexif() is the public API and exists on every image class, unlike the
    private _getexif() this used to call, which is only defined on JPEG, TIFF
    and PNG. The sub-IFD merge is not optional: cameras write DateTimeOriginal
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
    if HAS_PILLOW:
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
    if not os.path.exists(dst) and desired not in reserved:
        return desired
    base, ext = os.path.splitext(desired)
    i = 1
    while True:
        candidate = f"{base}_{i}{ext}"
        if not os.path.exists(os.path.join(directory, candidate)) and candidate not in reserved:
            return candidate
        i += 1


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

    if not os.path.isdir(directory):
        print_error(f"The directory '{directory}' does not exist.")
        return False

    # Sort files to ensure predictable sequence numbering
    files = sorted([f for f in os.listdir(directory) if os.path.isfile(os.path.join(directory, f))])

    if ext_filter:
        files = [f for f in files if f.lower().endswith(ext_filter.lower())]

    if not files:
        print_warning("No files found to process.")
        return True

    if mode == 'reemplazo' and not old_text:
        print_error("Replace mode needs the text to find (--old-text).")
        return False

    count_start = 1
    if mode == 'patron':
        if not pattern:
            detected, det_count, det_max = detect_dominant_pattern(directory, ext_filter)
            if detected:
                console.print(
                    f"[dim]No pattern provided. Auto-detected dominant pattern: "
                    f"[bold]{detected}[/bold] ({det_count} file(s), max index: {det_max}).[/dim]"
                )
                pattern = detected
            else:
                print_error(
                    "Pattern is required in 'patron' mode. "
                    "Tip: use a placeholder like 'photo_{:03d}' (no extension)."
                )
                return False

        try:
            pattern.format(1)
        except (ValueError, KeyError, IndexError, AttributeError, TypeError):
            print_error(
                f"Invalid pattern: '{pattern}'. "
                "Use a placeholder like 'photo_{:03d}' (no extension)."
            )
            return False

        matching, pending, max_index = _split_pattern_files(files, pattern)
        if matching:
            if continue_sequence is False:
                console.print(
                    f"[dim]Detected {len(matching)} file(s) already in sequence "
                    f"(max index: {max_index}). Restarting numbering from 1.[/dim]"
                )
            else:
                console.print(
                    f"[dim]Detected {len(matching)} file(s) already in sequence "
                    f"(max index: {max_index}). Continuing from {max_index + 1}.[/dim]"
                )
                files = pending
                count_start = max_index + 1

    if not files:
        print_warning("No new files to rename — every file already matches the pattern.")
        return True

    print_step(f"Processing {len(files)} files in '{directory}'...")
    print_step(f"Mode: {mode}")

    if not apply_changes:
        console.print("[yellow]DRY-RUN MODE: No real changes will be made.[/yellow]\n")

    # Build the full plan (source → destination) to handle collisions before applying.
    plan: List[Tuple[str, str]] = []
    reserved: set = set()
    count = count_start
    for filename in files:
        cancel.check()
        new_name = generate_new_name(
            filename=filename,
            directory=directory,
            mode=mode,
            index=count,
            pattern=pattern,
            date_format=date_format,
            keep_name=keep_name,
            old_text=old_text,
            new_text=new_text,
        )

        if new_name == filename:
            count += 1
            continue

        # Collision handling
        if os.path.exists(os.path.join(directory, new_name)) or new_name in reserved:
            if auto_version:
                versioned = _auto_version_name(directory, new_name, reserved)
                console.print(
                    f"[yellow][!][/yellow] '{new_name}' already exists; versioned to '{versioned}'"
                )
                new_name = versioned
            else:
                console.print(
                    f"[bold red][!][/bold red] Conflict: '{new_name}' already exists. Skipping '{filename}'."
                )
                count += 1
                continue

        plan.append((filename, new_name))
        reserved.add(new_name)
        count += 1

    if not plan:
        print_warning("No changes to apply.")
        return True

    # Display the plan
    for src_name, dst_name in plan:
        console.print(f"'{src_name}' -> '{dst_name}'")

    if preview and apply_changes:
        if not prompt.confirm(f"Apply these {len(plan)} renames?", default=True):
            print_warning("Cancelled by user. No changes applied.")
            return True

    # Apply renames
    if apply_changes:
        applied = 0
        try:
            for src_name, dst_name in plan:
                cancel.check()
                try:
                    os.rename(os.path.join(directory, src_name), os.path.join(directory, dst_name))
                    applied += 1
                except OSError as e:
                    print_error(f"Error renaming '{src_name}': {e}")
        except cancel.Cancelled:
            # Nothing printed per file here, and renames cannot be undone, so
            # this is the only record of where it stopped.
            print_warning(f"Stopped: {applied}/{len(plan)} files had already been renamed.")
            raise
        print_success(f"Renaming complete. {applied}/{len(plan)} files processed.")
        return applied == len(plan)
    else:
        console.print("\n[dim]To apply these changes, add --apply (or turn on Apply in the menu).[/dim]")
        return True


def main():
    """Main entry point for the smart mass renamer CLI.
    """
    parser = ArgumentParser(description="Smart Mass File Renamer")
    
    parser.add_argument("directory", help="Target directory")
    parser.add_argument("--mode", choices=['patron', 'fecha', 'reemplazo'], required=True, help="Rename mode")
    parser.add_argument("--ext", help="Filter by extension (e.g., .jpg)")
    parser.add_argument("--aplicar", action="store_true", help="Apply real changes")
    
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

    try:
        result = run_massive_rename(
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
        )
    except KeyboardInterrupt:
        raise SystemExit(130)
    raise SystemExit(exit_code(result))

if __name__ == "__main__":
    main()
