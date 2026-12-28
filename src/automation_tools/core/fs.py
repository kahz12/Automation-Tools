from __future__ import annotations

from contextlib import contextmanager, suppress
import fnmatch
import os
import tempfile
from typing import Any, IO, Iterable, Iterator, Optional, Sequence

from automation_tools.core import cancel

# One directory walk for the whole toolkit.
#
# Every tool that scans a tree goes through `walk_files`, so they all agree on
# what a scan means: how symlinks are treated, which names are excluded, that a
# tool never reads back its own output folder, and in what order files come.
#
# The defaults here are the careful ones: symlinks are not followed, unreadable
# directories are skipped instead of raising, and the order is sorted so two
# runs over the same tree produce the same report.

DEFAULT_EXCLUDES = [".git", "node_modules", "__pycache__", "venv", ".venv", ".cache"]


def human_size(num_bytes: int, precision: int = 1) -> str:
    """Converts a byte count into a human-readable string (e.g., ``1.5 MB``)."""
    units = ("B", "KB", "MB", "GB", "TB")
    sign = "-" if num_bytes < 0 else ""
    size = float(abs(num_bytes))
    for unit in units:
        if size < 1024 or unit == units[-1]:
            return f"{sign}{size:.{precision}f} {unit}"
        size /= 1024
    return f"{sign}{size:.{precision}f} {units[-1]}"


def unique_path(
    path: str,
    *,
    policy: str = "rename",
    reserved: Optional[Iterable[str]] = None,
    suffix_before_ext: Optional[str] = None,
) -> Optional[str]:
    """Resolves a destination path against existing entries and reserved names.

    Uses ``os.path.lexists`` so dangling symlinks are treated as collisions,
    and ``os.path.normcase`` so case-insensitive filesystems (Android shared
    storage, macOS, Windows) do not silently collide.

    ``policy`` may be ``"rename"`` (append ``_1``, ``_2``…), ``"skip"``
    (return ``None``), or ``"overwrite"`` (return ``path`` unchanged).

    When ``suffix_before_ext`` is set (e.g. ``".enc"`` for ``doc.json.enc``),
    the disambiguator is placed before the inner extension (``doc_1.json.enc``)
    so stripping the outer suffix preserves the original file extension.
    """
    reserved_norm = {os.path.normcase(os.path.abspath(p)) for p in (reserved or ())}

    def _taken(candidate: str) -> bool:
        return (
            os.path.lexists(candidate)
            or os.path.normcase(os.path.abspath(candidate)) in reserved_norm
        )

    if not _taken(path):
        return path
    if policy == "skip":
        return None
    if policy == "overwrite":
        return path

    outer = ""
    inner = path
    if suffix_before_ext and inner.lower().endswith(suffix_before_ext.lower()):
        outer = inner[-len(suffix_before_ext):]
        inner = inner[:-len(suffix_before_ext)]

    base, ext = os.path.splitext(inner)
    index = 1
    while True:
        candidate = f"{base}_{index}{ext}{outer}"
        if not _taken(candidate):
            return candidate
        index += 1


@contextmanager
def atomic_write(
    path: str,
    *,
    mode: str = "wb",
    encoding: Optional[str] = None,
    newline: Optional[str] = None,
    perms: Optional[int] = None,
    fsync: bool = True,
    create_parents: bool = False,
) -> Iterator[IO[Any]]:
    """Writes to a random temporary sibling and atomically replaces ``path``.

    Using ``tempfile.NamedTemporaryFile`` in the target's directory guarantees
    same-filesystem atomic ``os.replace`` and avoids predictable ``.part``
    symlink races. On any failure, the temporary file is removed and the
    destination remains untouched.
    """
    abs_path = os.path.abspath(path)
    parent = os.path.dirname(abs_path) or "."
    if create_parents:
        os.makedirs(parent, exist_ok=True)
    stem = os.path.basename(abs_path)

    open_kwargs: dict[str, Any] = {
        "mode": mode,
        "dir": parent,
        "prefix": f".{stem}.",
        "suffix": ".tmp",
        "delete": False,
    }
    if "b" not in mode:
        open_kwargs["encoding"] = encoding if encoding is not None else "utf-8"
        if newline is not None:
            open_kwargs["newline"] = newline

    handle = tempfile.NamedTemporaryFile(**open_kwargs)  # noqa: SIM115
    tmp_path = handle.name
    try:
        if perms is not None and os.name == "posix":
            with suppress(OSError):
                os.chmod(tmp_path, perms)
        try:
            yield handle
            handle.flush()
            if fsync:
                with suppress(OSError):
                    os.fsync(handle.fileno())
        finally:
            handle.close()
        os.replace(tmp_path, abs_path)
    except BaseException:
        with suppress(OSError):
            os.unlink(tmp_path)
        raise


def matches_any(name: str, patterns: Sequence[str]) -> bool:
    """Whether `name` matches any of the glob patterns."""
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)


def is_hidden(rel_path: str) -> bool:
    """Whether any component of a relative path starts with a dot."""
    return any(part.startswith(".") for part in rel_path.replace(os.sep, "/").split("/") if part)


def walk_files(
    path: str,
    *,
    recursive: bool = True,
    excludes: Optional[Sequence[str]] = None,
    extensions: Optional[Sequence[str]] = None,
    include_hidden: bool = True,
    include_symlinks: bool = False,
    skip_dir: Optional[str] = None,
    match_relative: bool = False,
) -> Iterator[str]:
    """Yields the files under `path`, in a stable order.

    A path that is already a file yields just itself, still subject to the
    filters, so callers do not need the usual isfile/isdir branch.

    `excludes` are globs tested against each file's name and each directory's
    name; with `match_relative` the path relative to `path` counts too, which
    is what a pattern like "docs/*.md" needs.

    `skip_dir` is never descended into. It exists for the tools that write
    their results back into the tree they are reading: without it the second
    run picks up the first run's output.

    Symlinks are skipped unless asked for, and symlinked directories are never
    followed at all, which is what stops a loop from walking forever.

    Yielding is also a cancellation point, which is what makes every tool that
    scans a tree stoppable, including the ones that do their work as they walk.
    """
    patterns = list(excludes or [])
    suffixes = tuple(e.lower() for e in extensions) if extensions else None
    skip = os.path.abspath(skip_dir) if skip_dir else None
    root_path = path

    def _wanted(full: str, name: str) -> bool:
        if suffixes and not name.lower().endswith(suffixes):
            return False
        if not include_symlinks and os.path.islink(full):
            return False
        if patterns:
            subjects = [name]
            if match_relative:
                # A pattern should catch "docs/notes.md" as readily as
                # "notes.md", so both the relative path and the bare name are
                # candidates. Directory components are already handled by
                # pruning them out of the walk.
                subjects.append(os.path.relpath(full, root_path).replace(os.sep, "/"))
            if any(matches_any(subject, patterns) for subject in subjects):
                return False
        if not include_hidden:
            rel = os.path.relpath(full, root_path)
            if is_hidden(rel if rel != "." else name):
                return False
        return True

    if os.path.isfile(path):
        if _wanted(path, os.path.basename(path)):
            yield path
        return

    if not recursive:
        try:
            names = sorted(os.listdir(path))
        except OSError:
            return
        for name in names:
            cancel.check()
            full = os.path.join(path, name)
            if os.path.isfile(full) and _wanted(full, name):
                yield full
        return

    # onerror defaults to swallowing the error entirely; a folder we cannot
    # read is a folder with nothing in it as far as any of these tools go.
    for root, dirs, names in os.walk(path, onerror=lambda _: None):
        dirs[:] = sorted(
            d for d in dirs
            if not os.path.islink(os.path.join(root, d))
            and not (patterns and matches_any(d, patterns))
            and not (skip and os.path.abspath(os.path.join(root, d)) == skip)
            and not (not include_hidden and d.startswith("."))
        )
        for name in sorted(names):
            cancel.check()
            full = os.path.join(root, name)
            if _wanted(full, name):
                yield full
