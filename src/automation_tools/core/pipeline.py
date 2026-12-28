"""Declarative (TOML/JSON) and CLI tool pipeline runner.

Chains multiple tools sequentially under a single cancellation and progress
context, wiring each stage's ``ToolResult.files`` / ``ToolResult.text`` into
placeholders (``{prev_file}``, ``{prev_files}``, ``{prev_text}``, ``{input}``,
``{work}``, ``{step_N_file}``) for downstream stages while leaving unrelated
braces like ``photo_{:03d}`` completely untouched.
"""
from __future__ import annotations

from dataclasses import dataclass, field
import importlib
import json
import os
import re
import shlex
import sys
import tempfile
import tomllib
from typing import Any, Dict, List, Optional, Sequence, Tuple

from automation_tools.core import cancel, fs, parallel
from automation_tools.core.cli import exit_code
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.registry import get_tool, missing_extra_message
from automation_tools.core.result import ToolResult, capture_result, record_result

_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z_][a-zA-Z0-9_]*)\}")


@dataclass(slots=True)
class PipelineStep:
    """One tool invocation inside a pipeline."""

    tool: str
    args: List[str] = field(default_factory=list)
    name: str = ""
    stop_on_error: Optional[bool] = None

    @property
    def label(self) -> str:
        return self.name or self.tool


@dataclass(slots=True)
class PipelineSpec:
    """Declarative multi-step pipeline definition."""

    name: str
    steps: List[PipelineStep]
    stop_on_error: bool = True
    description: str = ""


@dataclass(slots=True)
class StepOutcome:
    """Result recorded for a single pipeline step."""

    index: int
    name: str
    tool: str
    ok: bool
    exit_code: int
    files: List[str] = field(default_factory=list)
    text: Optional[str] = None
    data: Dict[str, Any] = field(default_factory=dict)
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {
            "index": self.index,
            "name": self.name,
            "tool": self.tool,
            "ok": self.ok,
            "exit_code": self.exit_code,
        }
        if self.files:
            out["files"] = list(self.files)
        if self.error:
            out["error"] = self.error
        return out


def _normalize_tool(tool_name: str) -> str:
    spec = get_tool(tool_name)
    if spec is not None:
        return spec.slug
    raise ValueError(f"Unknown tool '{tool_name}' in pipeline.")


def _split_shell_tokens(raw: str) -> List[str]:
    """Splits a command string into tokens without stripping Windows path backslashes."""
    is_windows = os.name == "nt"
    tokens = shlex.split(raw, posix=not is_windows)
    if not is_windows:
        return tokens
    cleaned: List[str] = []
    for tok in tokens:
        if len(tok) >= 2 and tok[0] == tok[-1] and tok[0] in ("'", '"'):
            cleaned.append(tok[1:-1])
        else:
            cleaned.append(tok)
    return cleaned


def load_pipeline(path: str) -> PipelineSpec:
    """Loads a pipeline specification from a ``.toml`` or ``.json`` file."""
    if not os.path.isfile(path):
        raise FileNotFoundError(f"Pipeline file not found: '{path}'")
    ext = os.path.splitext(path)[1].lower()
    with open(path, "rb") as fh:
        raw_bytes = fh.read()
    if ext == ".toml":
        doc = tomllib.loads(raw_bytes.decode("utf-8"))
    else:
        doc = json.loads(raw_bytes.decode("utf-8"))
    if not isinstance(doc, dict):
        raise ValueError(f"Pipeline file '{path}' must contain a table/object.")

    raw_steps = doc.get("steps")
    if not isinstance(raw_steps, list) or not raw_steps:
        raise ValueError(f"Pipeline '{path}' must declare a non-empty 'steps' list.")

    steps: List[PipelineStep] = []
    for idx, entry in enumerate(raw_steps, 1):
        if isinstance(entry, str):
            tokens = _split_shell_tokens(entry)
            if not tokens:
                raise ValueError(f"Step {idx} is empty.")
            slug = _normalize_tool(tokens[0])
            steps.append(PipelineStep(tool=slug, args=tokens[1:]))
            continue
        if not isinstance(entry, dict) or not entry.get("tool"):
            raise ValueError(f"Step {idx} must define a 'tool' name.")
        slug = _normalize_tool(str(entry["tool"]))
        raw_args = entry.get("args") or []
        if isinstance(raw_args, str):
            args = _split_shell_tokens(raw_args)
        elif isinstance(raw_args, list):
            args = [str(a) for a in raw_args]
        else:
            raise ValueError(f"Step {idx} 'args' must be a list or string.")
        step_stop = entry.get("stop_on_error")
        steps.append(PipelineStep(
            tool=slug,
            args=args,
            name=str(entry.get("name", "") or ""),
            stop_on_error=bool(step_stop) if step_stop is not None else None,
        ))

    name = str(doc.get("name") or os.path.splitext(os.path.basename(path))[0])
    return PipelineSpec(
        name=name,
        steps=steps,
        stop_on_error=bool(doc.get("stop_on_error", True)),
        description=str(doc.get("description", "") or ""),
    )


def parse_cli_steps(
    step_strings: Sequence[str],
    *,
    name: str = "cli-pipeline",
    stop_on_error: bool = True,
) -> PipelineSpec:
    """Parses inline CLI step specs (``"tool arg1 arg2"``) into a ``PipelineSpec``."""
    steps: List[PipelineStep] = []
    for idx, raw in enumerate(step_strings, 1):
        tokens = _split_shell_tokens(raw)
        if not tokens:
            raise ValueError(f"Pipeline step {idx} is empty.")
        slug = _normalize_tool(tokens[0])
        steps.append(PipelineStep(tool=slug, args=tokens[1:]))
    if not steps:
        raise ValueError("At least one pipeline step is required.")
    return PipelineSpec(name=name, steps=steps, stop_on_error=stop_on_error)


def _render_arg(template: str, ctx: Dict[str, str]) -> str:
    """Substitutes only known ``{key}`` tokens so format patterns like ``{:03d}`` survive."""
    def _replace(match: re.Match[str]) -> str:
        key = match.group(1)
        return ctx[key] if key in ctx else match.group(0)

    return _PLACEHOLDER_RE.sub(_replace, template)


def _invoke_tool(slug: str, args: List[str]) -> Tuple[int, Optional[ToolResult], Optional[str]]:
    """Runs one tool CLI ``main()`` in-process, capturing exit code and ``ToolResult``."""
    try:
        module = importlib.import_module(f"automation_tools.tools.{slug}")
    except ModuleNotFoundError as exc:
        spec = get_tool(slug)
        msg = (
            missing_extra_message(spec.extra, exc.name)
            if spec and spec.extra
            else f"Missing dependency '{exc.name}' for '{slug}'."
        )
        print_error(msg)
        return 1, None, msg

    entry = getattr(module, "main", None)
    if not callable(entry):
        msg = f"Tool '{slug}' has no CLI entry point."
        print_error(msg)
        return 2, None, msg

    old_argv = sys.argv
    sys.argv = [f"atools {slug}", *args]
    code = 0
    error: Optional[str] = None
    captured: List[ToolResult] = []
    try:
        with capture_result() as captured:
            ret = entry()
            code = exit_code(ret)
    except SystemExit as exc:
        val = exc.code
        code = val if isinstance(val, int) else (0 if val is None else 1)
    except cancel.Cancelled:
        raise
    except KeyboardInterrupt:
        raise
    except Exception as exc:
        code = 1
        error = str(exc) or exc.__class__.__name__
        print_error(f"Step '{slug}' failed: {error}")
    finally:
        sys.argv = old_argv

    latest = captured[-1] if captured else None
    return code, latest, error


def run_pipeline(
    spec: PipelineSpec,
    *,
    initial_input: str = "",
    work_dir: Optional[str] = None,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> ToolResult:
    """Executes all steps of ``spec`` in order, passing results between stages."""
    total = len(spec.steps)
    print_step(f"Running pipeline [bold]{spec.name}[/bold] ({total} step(s))…")

    temp_ctx = tempfile.TemporaryDirectory(prefix="atools-pipe-") if work_dir is None else None
    try:
        active_work = temp_ctx.name if temp_ctx is not None else os.path.abspath(work_dir or ".")
        if work_dir is not None:
            os.makedirs(active_work, exist_ok=True)

        ctx: Dict[str, str] = {
            "input": initial_input,
            "work": active_work,
            "prev_file": initial_input,
            "prev_files": initial_input,
            "prev_text": "",
        }
        if initial_input:
            ctx["input_dir"] = (
                initial_input if os.path.isdir(initial_input)
                else (os.path.dirname(os.path.abspath(initial_input)) or ".")
            )
            ctx["input_name"] = os.path.basename(initial_input)
            ctx["input_stem"] = os.path.splitext(os.path.basename(initial_input))[0]

        outcomes: List[StepOutcome] = []
        all_files: List[str] = []
        last_text: Optional[str] = None
        all_ok = True

        for idx, step in enumerate(spec.steps, 1):
            cancel.check()
            rendered = [_render_arg(a, ctx) for a in step.args]
            console.print(
                f"[bold #22d3ee]▸ Step {idx}/{total}[/] "
                f"[bold]{step.label}[/bold] [dim]({step.tool})[/dim]"
            )
            if progress_callback is not None:
                progress_callback(float(idx - 1), float(total), f"Step {idx}/{total}: {step.label}")

            code, tool_res, err = _invoke_tool(step.tool, rendered)
            ok = code == 0 and (tool_res.ok if tool_res is not None else True)
            step_files = list(tool_res.files) if tool_res else []
            step_text = tool_res.text if tool_res else None
            step_data = dict(tool_res.data) if tool_res else {}
            step_err = err or (tool_res.error if tool_res else None)

            # Bridge text-only tools (e.g. OCR/web_clipper without --out) to
            # file-expecting downstream tools by staging their text in active_work.
            if ok and not step_files and step_text:
                staged = os.path.join(active_work, f"step_{idx}_{step.tool}.txt")
                with fs.atomic_write(staged, mode="w", encoding="utf-8", create_parents=True) as fh:
                    fh.write(step_text)
                step_files = [staged]

            outcome = StepOutcome(
                index=idx,
                name=step.label,
                tool=step.tool,
                ok=ok,
                exit_code=code if not ok else 0,
                files=step_files,
                text=step_text,
                data=step_data,
                error=step_err,
            )
            outcomes.append(outcome)

            if step_files:
                all_files.extend(step_files)
                ctx["prev_file"] = step_files[0]
                ctx["prev_files"] = ",".join(step_files)
                ctx[f"step_{idx}_file"] = step_files[0]
            if step_text is not None:
                last_text = step_text
                ctx["prev_text"] = step_text
                ctx[f"step_{idx}_text"] = step_text

            if progress_callback is not None:
                progress_callback(float(idx), float(total), f"Finished {idx}/{total}: {step.label}")

            if not ok:
                all_ok = False
                should_stop = spec.stop_on_error if step.stop_on_error is None else step.stop_on_error
                if should_stop:
                    print_error(f"Pipeline '{spec.name}' stopped at step {idx} ({step.label}).")
                    break
                print_warning(f"Step {idx} ({step.label}) failed; continuing pipeline.")

        if all_ok:
            print_success(f"Pipeline '{spec.name}' completed ({len(outcomes)}/{total} steps).")

        # Only expose persisted files (temp_ctx cleans up on exit unless work_dir was given).
        final_files = [f for f in all_files if work_dir is not None or not f.startswith(active_work)]
        result = ToolResult(
            ok=all_ok,
            exit_code=0 if all_ok else (outcomes[-1].exit_code or 1 if outcomes else 1),
            data={
                "pipeline": spec.name,
                "steps_total": total,
                "steps_run": len(outcomes),
                "steps": [o.to_dict() for o in outcomes],
            },
            files=final_files,
            text=last_text,
            error=None if all_ok else f"Pipeline '{spec.name}' had failing step(s).",
        )
        return record_result(result)
    finally:
        if temp_ctx is not None:
            temp_ctx.cleanup()


__all__ = [
    "PipelineSpec",
    "PipelineStep",
    "StepOutcome",
    "load_pipeline",
    "parse_cli_steps",
    "run_pipeline",
]
