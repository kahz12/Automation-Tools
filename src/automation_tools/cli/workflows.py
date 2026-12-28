"""CLI subcommands for ``atools preset``, ``atools pipeline``, and ``atools watch``."""
from __future__ import annotations

import os
import sys
from typing import List, Optional

from rich.table import Table

from automation_tools.core.cli import ArgumentParser, int_range
from automation_tools.core.logger import console, print_error, print_success, print_warning
from automation_tools.core.pipeline import (
    _invoke_tool,
    load_pipeline,
    parse_cli_steps,
    run_pipeline,
)
from automation_tools.core.presets import (
    Preset,
    delete_preset,
    get_preset,
    load_presets,
    save_preset,
)
from automation_tools.core.result import ToolResult, record_result
from automation_tools.core.watch import run_watch


def _split_preset_save_args(argv: List[str]) -> tuple[List[str], List[str]]:
    """Splits ``preset save`` own options from the target tool's arguments."""
    if "--" in argv:
        idx = argv.index("--")
        return argv[:idx], argv[idx + 1:]

    own: List[str] = []
    tool_args: List[str] = []
    pos_seen = 0
    i = 0
    while i < len(argv):
        tok = argv[i]
        if tok in ("--desc", "--description", "--file"):
            own.append(tok)
            if i + 1 < len(argv):
                own.append(argv[i + 1])
                i += 2
                continue
        elif pos_seen >= 2:
            tool_args.extend(argv[i:])
            break
        elif tok in ("-h", "--help"):
            own.append(tok)
        elif not tok.startswith("-"):
            own.append(tok)
            pos_seen += 1
        else:
            own.append(tok)
        i += 1
    return own, tool_args


def run_preset_command(argv: Optional[List[str]] = None) -> int:
    """Entry point for ``atools preset <list|show|save|delete|run>``."""
    args_list = list(sys.argv[1:] if argv is None else argv)

    # Intercept `save` and `run` so target tool flags pass through unparsed.
    if args_list and args_list[0] == "save":
        own, tool_args = _split_preset_save_args(args_list[1:])
        p = ArgumentParser(prog="atools preset save", description="Save a named tool preset.")
        p.add_argument("name", help="Preset name (letters, digits, '.', '_' or '-').")
        p.add_argument("tool", help="Target tool slug (e.g. image_processor, flac_check).")
        p.add_argument("--desc", "--description", dest="desc", default="", help="Short description.")
        p.add_argument("--file", dest="file_path", default=None, help="Target presets .json/.toml file.")
        ns = p.parse_args(own)
        try:
            written = save_preset(
                Preset(name=ns.name, tool=ns.tool, args=tool_args, description=ns.desc),
                path=ns.file_path,
            )
        except (ValueError, OSError) as exc:
            print_error(str(exc))
            record_result(ToolResult(ok=False, error=str(exc)))
            return 1
        print_success(f"Saved preset '{ns.name}' ({ns.tool}) → {written}")
        record_result(ToolResult(
            ok=True,
            data={"name": ns.name, "tool": ns.tool, "args": tool_args},
            files=[written],
        ))
        return 0

    if args_list and args_list[0] == "run":
        raw = args_list[1:]
        file_path: Optional[str] = None
        rest: List[str] = []
        i = 0
        while i < len(raw):
            if raw[i] == "--file" and i + 1 < len(raw):
                file_path = raw[i + 1]
                i += 2
                continue
            rest.append(raw[i])
            i += 1
        if not rest or rest[0] in ("-h", "--help"):
            console.print("Usage: atools preset run <name> [--file PATH] [extra tool args...]")
            return 0 if rest else 2
        name, extra_args = rest[0], rest[1:]
        if extra_args and extra_args[0] == "--":
            extra_args = extra_args[1:]
        preset = get_preset(name, path=file_path)
        if preset is None:
            msg = f"Preset '{name}' not found."
            print_error(msg)
            record_result(ToolResult(ok=False, exit_code=2, error=msg))
            return 2
        combined_args = [*preset.args, *extra_args]
        code, res, err = _invoke_tool(preset.tool, combined_args)
        if res is not None:
            record_result(res)
        elif code != 0:
            record_result(ToolResult(ok=False, exit_code=code, error=err))
        return code

    parser = ArgumentParser(
        prog="atools preset",
        description="Manage and run shared CLI/TUI presets (JSON or TOML).",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_list = sub.add_parser("list", help="List saved presets.")
    p_list.add_argument("--tool", help="Filter by tool slug.")
    p_list.add_argument("--file", dest="file_path", help="Read presets from a specific file.")

    p_show = sub.add_parser("show", help="Show details of a saved preset.")
    p_show.add_argument("name", help="Preset name.")
    p_show.add_argument("--file", dest="file_path", help="Read presets from a specific file.")

    p_del = sub.add_parser("delete", help="Delete a saved preset.")
    p_del.add_argument("name", help="Preset name.")
    p_del.add_argument("--file", dest="file_path", help="Target presets file.")

    # Document save & run in --help as well.
    sub.add_parser("save", help="Save a preset: atools preset save <name> <tool> [tool args...]")
    sub.add_parser("run", help="Run a saved preset: atools preset run <name> [extra args...]")

    ns = parser.parse_args(args_list)

    if ns.action == "list":
        found = load_presets(ns.file_path, tool=ns.tool)
        if not found:
            print_warning("No presets saved.")
        else:
            table = Table(title="Saved presets", header_style="bold cyan")
            table.add_column("Name")
            table.add_column("Tool")
            table.add_column("Args / Fields")
            table.add_column("Description")
            for name in sorted(found):
                pr = found[name]
                summary = " ".join(pr.args) if pr.args else f"{len(pr.fields)} TUI field(s)"
                table.add_row(name, pr.tool, summary, pr.description)
            console.print(table)
        record_result(ToolResult(
            ok=True,
            data={"presets": {k: v.to_dict() for k, v in sorted(found.items())}},
        ))
        return 0

    if ns.action == "show":
        shown = get_preset(ns.name, path=ns.file_path)
        if shown is None:
            msg = f"Preset '{ns.name}' not found."
            print_error(msg)
            record_result(ToolResult(ok=False, exit_code=2, error=msg))
            return 2
        console.print(f"[bold #22d3ee]{shown.name}[/] → [bold]{shown.tool}[/bold]")
        if shown.description:
            console.print(f"  {shown.description}")
        if shown.args:
            console.print(f"  args: {' '.join(shown.args)}")
        if shown.fields:
            console.print(f"  fields: {shown.fields}")
        record_result(ToolResult(ok=True, data={"name": shown.name, **shown.to_dict()}))
        return 0

    if ns.action == "delete":
        removed = delete_preset(ns.name, path=ns.file_path)
        if not removed:
            msg = f"Preset '{ns.name}' not found."
            print_error(msg)
            record_result(ToolResult(ok=False, exit_code=1, error=msg))
            return 1
        print_success(f"Deleted preset '{ns.name}'.")
        record_result(ToolResult(ok=True, data={"deleted": ns.name}))
        return 0

    return 2


def run_pipeline_command(argv: Optional[List[str]] = None) -> int:
    """Entry point for ``atools pipeline <run|exec>``."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    parser = ArgumentParser(
        prog="atools pipeline",
        description="Chain multiple tools sequentially using declarative files or inline steps.",
    )
    sub = parser.add_subparsers(dest="action", required=True)

    p_run = sub.add_parser("run", help="Execute a TOML or JSON pipeline file.")
    p_run.add_argument("file", help="Path to a .toml or .json pipeline file.")
    p_run.add_argument("--input", default="", help="Initial {input} / {prev_file} value.")
    p_run.add_argument("--work-dir", default=None, help="Persist intermediate files into DIR.")
    p_run.add_argument("--continue-on-error", action="store_true",
                       help="Keep running remaining steps even if a step fails.")

    p_exec = sub.add_parser("exec", help="Execute inline steps: \"tool1 args\" \"tool2 {prev_file}\"")
    p_exec.add_argument("steps", nargs="+", help="One quoted command string per stage.")
    p_exec.add_argument("--input", default="", help="Initial {input} / {prev_file} value.")
    p_exec.add_argument("--work-dir", default=None, help="Persist intermediate files into DIR.")
    p_exec.add_argument("--name", default="cli-pipeline", help="Pipeline label.")
    p_exec.add_argument("--continue-on-error", action="store_true",
                        help="Keep running remaining steps even if a step fails.")

    ns = parser.parse_args(args_list)
    try:
        if ns.action == "run":
            spec = load_pipeline(ns.file)
            if ns.continue_on_error:
                spec.stop_on_error = False
        else:
            spec = parse_cli_steps(
                ns.steps,
                name=ns.name,
                stop_on_error=not ns.continue_on_error,
            )
    except (OSError, ValueError) as exc:
        print_error(str(exc))
        record_result(ToolResult(ok=False, exit_code=2, error=str(exc)))
        return 2

    res = run_pipeline(spec, initial_input=ns.input, work_dir=ns.work_dir)
    return res.exit_code


def run_watch_command(argv: Optional[List[str]] = None) -> int:
    """Entry point for ``atools watch <directory> [options] [-- tool_args...]``."""
    raw = list(sys.argv[1:] if argv is None else argv)
    if "--" in raw:
        split_idx = raw.index("--")
        own_args, tool_args = raw[:split_idx], raw[split_idx + 1:]
    else:
        own_args, tool_args = raw, []

    parser = ArgumentParser(
        prog="atools watch",
        description="Pure-Python debounced directory watcher (no external dependencies).",
    )
    parser.add_argument("directory", help="Folder to watch for new or modified files.")
    target_group = parser.add_mutually_exclusive_group()
    target_group.add_argument("--tool", help="Tool slug to run for each settled file.")
    target_group.add_argument("--preset", help="Saved preset name to run for each settled file.")
    target_group.add_argument("--pipeline", help="TOML/JSON pipeline file to run with --input {path}.")
    parser.add_argument("--preset-file", default=None, help="Custom presets file when using --preset.")
    parser.add_argument("--recursive", action="store_true", help="Watch subdirectories recursively.")
    parser.add_argument("--ext", nargs="*", default=None, help="Only trigger for these extensions (e.g. .jpg .png).")
    parser.add_argument("-x", "--exclude", nargs="*", default=None, help="Glob patterns to ignore.")
    parser.add_argument("--poll", type=float, default=0.5, help="Polling interval in seconds (default: 0.5).")
    parser.add_argument("--debounce", type=float, default=1.5, help="Stabilization window in seconds (default: 1.5).")
    parser.add_argument("--include-temp", action="store_true",
                        help="Do not ignore .part/.crdownload/.tmp files.")
    parser.add_argument("--existing", action="store_true",
                        help="Also fire once for files already present on startup.")
    parser.add_argument("--once", action="store_true", help="Exit after handling the first event.")
    parser.add_argument("--max-events", type=int_range(1), default=None,
                        help="Stop automatically after handling N events.")
    parser.add_argument("--max-seconds", type=float, default=None,
                        help="Stop automatically after N seconds.")
    ns = parser.parse_args(own_args)

    if ns.poll <= 0:
        parser.error("--poll must be > 0")
    if ns.debounce < 0:
        parser.error("--debounce must be >= 0")

    max_events = 1 if ns.once else ns.max_events
    if ns.pipeline and not os.path.isfile(ns.pipeline):
        msg = f"Pipeline file not found: '{ns.pipeline}'"
        print_error(msg)
        record_result(ToolResult(ok=False, exit_code=2, error=msg))
        return 2

    res = run_watch(
        ns.directory,
        tool=ns.tool,
        tool_args=tool_args,
        preset_name=ns.preset,
        preset_file=ns.preset_file,
        pipeline_path=ns.pipeline,
        recursive=ns.recursive,
        extensions=ns.ext,
        excludes=ns.exclude,
        poll_interval=ns.poll,
        debounce=ns.debounce,
        ignore_temp=not ns.include_temp,
        trigger_existing=ns.existing,
        max_events=max_events,
        max_seconds=ns.max_seconds,
    )
    return res.exit_code


__all__ = [
    "run_pipeline_command",
    "run_preset_command",
    "run_watch_command",
]
