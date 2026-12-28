"""Pure-Python debounced directory watcher (zero external dependencies).

Monitors a directory via periodic ``(mtime_ns, size)`` snapshots so it works
identically on Linux, macOS, Windows, and Android/Termux ``/storage/emulated/0``
without native C extensions or inotify quirks.

Features:
  - Automatic ignoring of in-progress downloads/temp files (``.part``,
    ``.crdownload``, ``.tmp``, ``.partial``, ``.swp``, ``~$*``).
  - Debounce / stabilization window so files still being written are only
    dispatched once their size and mtime stop changing.
  - Cooperative cancellation via ``core.cancel``.
  - Direct dispatch to a tool, saved preset, pipeline file, or Python callback.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import time
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from automation_tools.core import cancel, fs
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.pipeline import _invoke_tool, _render_arg, load_pipeline, run_pipeline
from automation_tools.core.presets import get_preset
from automation_tools.core.result import ToolResult, record_result

_TEMP_SUFFIXES = (
    ".part",
    ".crdownload",
    ".tmp",
    ".temp",
    ".download",
    ".partial",
    ".swp",
    ".swx",
    ".bak~",
)
_TEMP_PREFIXES = ("~$", ".#", ".~")


def is_temp_file(path: str) -> bool:
    """True when ``path`` looks like an in-progress download or editor temp file."""
    name = os.path.basename(path).lower()
    if not name:
        return True
    if any(name.startswith(prefix) for prefix in _TEMP_PREFIXES):
        return True
    return any(name.endswith(suffix) for suffix in _TEMP_SUFFIXES)


@dataclass(frozen=True, slots=True)
class WatchEvent:
    """A settled filesystem change ready to be acted upon."""

    path: str
    kind: str  # "created" | "modified"
    size: int
    mtime_ns: int


class DirectoryWatcher:
    """Snapshot-based watcher with debounce stabilization."""

    def __init__(
        self,
        directory: str,
        *,
        recursive: bool = False,
        extensions: Optional[Sequence[str]] = None,
        excludes: Optional[Sequence[str]] = None,
        debounce: float = 1.5,
        ignore_temp: bool = True,
        trigger_existing: bool = False,
    ) -> None:
        self.directory = os.path.abspath(directory)
        self.recursive = recursive
        self.extensions = tuple(
            e.lower() if e.startswith(".") else f".{e.lower()}"
            for e in (extensions or ())
            if e.strip()
        )
        self.excludes = list(excludes or [])
        self.debounce = max(0.0, float(debounce))
        self.ignore_temp = ignore_temp

        initial = self._snapshot()
        if trigger_existing:
            self._baseline: Dict[str, Tuple[int, int]] = {}
            now = time.monotonic()
            self._pending: Dict[str, Tuple[Tuple[int, int], float, str]] = {
                path: (sig, now - self.debounce, "created")
                for path, sig in initial.items()
            }
        else:
            self._baseline = initial
            self._pending = {}

    def _snapshot(self) -> Dict[str, Tuple[int, int]]:
        snap: Dict[str, Tuple[int, int]] = {}
        if not os.path.isdir(self.directory):
            return snap
        for full in fs.walk_files(
            self.directory,
            recursive=self.recursive,
            excludes=self.excludes or None,
            extensions=self.extensions or None,
        ):
            if self.ignore_temp and is_temp_file(full):
                continue
            try:
                st = os.stat(full)
            except OSError:
                continue
            snap[full] = (st.st_mtime_ns, st.st_size)
        return snap

    def poll(self, now: Optional[float] = None) -> List[WatchEvent]:
        """Takes a new snapshot and returns events whose debounce window elapsed."""
        ts = time.monotonic() if now is None else now
        current = self._snapshot()

        # Drop files that disappeared so re-creating them later fires cleanly.
        for gone in [p for p in self._baseline if p not in current]:
            del self._baseline[gone]
        for gone in [p for p in self._pending if p not in current]:
            del self._pending[gone]

        # Record new / changed files or refresh debounce if still being written.
        for path, sig in current.items():
            base_sig = self._baseline.get(path)
            if base_sig == sig:
                self._pending.pop(path, None)
                continue
            kind = "created" if base_sig is None else "modified"
            prev = self._pending.get(path)
            if prev is None or prev[0] != sig:
                self._pending[path] = (sig, ts, kind)

        # Emit files that have remained stable for at least `debounce` seconds.
        ready: List[WatchEvent] = []
        for path in sorted(list(self._pending)):
            sig, last_change, kind = self._pending[path]
            if ts - last_change >= self.debounce:
                self._baseline[path] = sig
                del self._pending[path]
                ready.append(WatchEvent(path=path, kind=kind, size=sig[1], mtime_ns=sig[0]))
        return ready


def _event_context(event: WatchEvent, watch_dir: str) -> Dict[str, str]:
    name = os.path.basename(event.path)
    stem, ext = os.path.splitext(name)
    return {
        "path": event.path,
        "file": event.path,
        "dir": os.path.dirname(event.path) or watch_dir,
        "watch_dir": watch_dir,
        "name": name,
        "stem": stem,
        "ext": ext,
        "event": event.kind,
    }


def _dispatch_event(
    event: WatchEvent,
    watch_dir: str,
    *,
    tool: Optional[str] = None,
    tool_args: Sequence[str] = (),
    preset_name: Optional[str] = None,
    preset_file: Optional[str] = None,
    pipeline_path: Optional[str] = None,
    on_event: Optional[Callable[[WatchEvent], Any]] = None,
) -> bool:
    if on_event is not None:
        return on_event(event) is not False

    ctx = _event_context(event, watch_dir)

    if pipeline_path:
        spec = load_pipeline(pipeline_path)
        res = run_pipeline(spec, initial_input=event.path)
        return res.ok

    if preset_name:
        preset = get_preset(preset_name, path=preset_file)
        if preset is None:
            print_error(f"Watch preset '{preset_name}' not found.")
            return False
        raw_args = [*preset.args, *tool_args]
        rendered = [_render_arg(a, ctx) for a in raw_args]
        if not any(a in raw_args for a in ("{path}", "{file}", "{dir}")) and not any(
            "{path}" in a or "{file}" in a or "{dir}" in a for a in raw_args
        ):
            rendered.insert(0, event.path)
        code, _res, _err = _invoke_tool(preset.tool, rendered)
        return code == 0

    if tool:
        rendered = [_render_arg(a, ctx) for a in tool_args] if tool_args else [event.path]
        code, _res, _err = _invoke_tool(tool, rendered)
        return code == 0

    console.print(f"  [bold #22d3ee]{event.kind}[/] {event.path} [dim]({event.size} B)[/dim]")
    return True


def run_watch(
    directory: str,
    *,
    tool: Optional[str] = None,
    tool_args: Sequence[str] = (),
    preset_name: Optional[str] = None,
    preset_file: Optional[str] = None,
    pipeline_path: Optional[str] = None,
    on_event: Optional[Callable[[WatchEvent], Any]] = None,
    recursive: bool = False,
    extensions: Optional[Sequence[str]] = None,
    excludes: Optional[Sequence[str]] = None,
    poll_interval: float = 0.5,
    debounce: float = 1.5,
    ignore_temp: bool = True,
    trigger_existing: bool = False,
    max_events: Optional[int] = None,
    max_seconds: Optional[float] = None,
) -> ToolResult:
    """Watches ``directory`` and dispatches settled file events until cancelled or capped."""
    if not os.path.isdir(directory):
        msg = f"Watch directory does not exist: '{directory}'"
        print_error(msg)
        return record_result(ToolResult(ok=False, error=msg))

    watcher = DirectoryWatcher(
        directory,
        recursive=recursive,
        extensions=extensions,
        excludes=excludes,
        debounce=debounce,
        ignore_temp=ignore_temp,
        trigger_existing=trigger_existing,
    )
    print_step(
        f"Watching [bold]{os.path.abspath(directory)}[/bold] "
        f"(poll={poll_interval}s, debounce={debounce}s)…"
    )

    started = time.monotonic()
    handled: List[str] = []
    failed = 0
    try:
        while True:
            cancel.check()
            events = watcher.poll()
            for ev in events:
                cancel.check()
                console.print(f"[bold #a78bfa]⚡ {ev.kind}:[/] {os.path.basename(ev.path)}")
                ok = _dispatch_event(
                    ev,
                    watcher.directory,
                    tool=tool,
                    tool_args=tool_args,
                    preset_name=preset_name,
                    preset_file=preset_file,
                    pipeline_path=pipeline_path,
                    on_event=on_event,
                )
                handled.append(ev.path)
                if not ok:
                    failed += 1
                    print_warning(f"Action failed for '{os.path.basename(ev.path)}'.")
                if max_events is not None and len(handled) >= max_events:
                    print_success(f"Watch finished after {len(handled)} event(s).")
                    return record_result(ToolResult(
                        ok=failed == 0,
                        data={"directory": watcher.directory, "events": len(handled), "failed": failed},
                        files=handled,
                    ))

            if max_seconds is not None and (time.monotonic() - started) >= max_seconds:
                print_success(f"Watch timeout reached ({len(handled)} event(s) handled).")
                return record_result(ToolResult(
                    ok=failed == 0,
                    data={"directory": watcher.directory, "events": len(handled), "failed": failed},
                    files=handled,
                ))
            cancel.sleep(max(0.05, poll_interval))
    except KeyboardInterrupt:
        console.print("\n[yellow]Watch stopped by user.[/yellow]")
        return record_result(ToolResult(
            ok=failed == 0,
            exit_code=0 if failed == 0 else 1,
            data={"directory": watcher.directory, "events": len(handled), "failed": failed},
            files=handled,
        ))


__all__ = [
    "DirectoryWatcher",
    "WatchEvent",
    "is_temp_file",
    "run_watch",
]
