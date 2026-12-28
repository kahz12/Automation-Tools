import difflib
import importlib
import io
import json
import pkgutil
import sys
from contextlib import redirect_stderr, redirect_stdout
from typing import List, Optional

from rich.markup import escape

from automation_tools import tools as tools_package
from automation_tools.core import cancel, prompt
from automation_tools.core.cli import exit_code
from automation_tools.core.config import load_environment
from automation_tools.core.logger import console, print_error, setup_logger
from automation_tools.core.registry import TOOLS_BY_SLUG, missing_extra_message
from automation_tools.core.result import capture_result

# One command that reaches every tool: `atools vault ./docs encrypt`.
#
# Each tool module has its own argparse `main()`. Running a module file by path
# only works from a checkout, and only if `src` happens to be on the path, so an
# installed copy needs an entry point that can reach every tool. This one
# forwards the rest of the command line to the tool's own parser, so every flag
# and help text stays defined in one place: the tool itself.

USAGE = (
    "atools <tool|preset|pipeline|watch> [options]    ·    atools --list    ·    "
    "atools completions [bash|zsh|fish]    ·    atools <tool> --help"
)

# Option flags whose next token is a literal value (so `--old-text --json` keeps
# `"--json"` as the option value instead of switching the dispatcher to JSON mode).
_VALUE_TAKING_OPTIONS = frozenset({
    "-o", "--out", "--output", "--salida",
    "-d", "--dest", "--destination", "--destino",
    "--export", "--exportar",
    "--key", "--api-key", "--clave",
    "--provider", "--proveedor",
    "--model", "--modelo",
    "--base-url", "--url-base",
    "--workers", "--hilos", "--trabajadores",
    "--pattern", "--patron", "--patrón",
    "--old-text", "--texto-antiguo",
    "--new-text", "--texto-nuevo",
    "--keywords", "--palabras-clave",
    "--regex", "--expresion-regular",
    "--password", "--contrasena", "--contraseña",
    "--password-file", "--archivo-contrasena", "--archivo-contraseña",
    "--separator", "--separador",
    "--text", "--texto",
})


def available_tools() -> List[str]:
    """Every tool module that ships in the package, discovered, not hardcoded."""
    discovered = {
        module.name for module in pkgutil.iter_modules(tools_package.__path__)
        if not module.name.startswith("_")
    }
    return sorted(discovered | set(TOOLS_BY_SLUG))


def _print_catalogue() -> None:
    names = available_tools()
    console.print(f"[bold #22d3ee]{escape(USAGE)}[/]\n")
    console.print(f"[dim]{len(names)} tools:[/dim]")
    width = max(len(n) for n in names) + 2
    columns = max(1, 76 // width)
    for row in range(0, len(names), columns):
        console.print("  " + "".join(n.ljust(width) for n in names[row:row + columns]))
    console.print("\n[dim]The interactive menu is `automation-tools`.[/dim]")


def _json_requested(args: List[str]) -> tuple[bool, List[str]]:
    """Extract the machine-output switch without clobbering values or ``--``."""
    json_mode = False
    cleaned: List[str] = []
    after_double_dash = False
    skip_next = False

    for arg in args:
        if after_double_dash:
            cleaned.append(arg)
            continue
        if skip_next:
            cleaned.append(arg)
            skip_next = False
            continue
        if arg == "--":
            after_double_dash = True
            cleaned.append(arg)
            continue
        if arg in ("--json", "--json-output"):
            json_mode = True
            continue
        if arg in _VALUE_TAKING_OPTIONS:
            skip_next = True
        cleaned.append(arg)

    return json_mode, cleaned


def _print_json(payload: dict[str, object], code: int) -> None:
    json.dump(payload, sys.stdout, ensure_ascii=False)
    sys.stdout.write("\n")
    raise SystemExit(code)


def _decline(_message: str, _default: bool) -> bool:
    """Answers every interactive confirmation in JSON mode without blocking."""
    return False


def _deny_secret(_message: str) -> Optional[str]:
    """Refuses interactive secret prompts in JSON mode instead of hanging on /dev/tty."""
    print_error(
        "Cannot prompt for a secret in --json mode; pass --password-file, "
        "an explicit option, or set the corresponding environment variable."
    )
    return None


def _run_json(name: str, entry: object, rest: List[str]) -> None:
    """Run a tool while keeping stdout a single valid JSON document."""
    output = io.StringIO()
    errors = io.StringIO()
    old_argv = sys.argv
    sys.argv = [f"atools {name}"] + rest
    code = 0
    error: Optional[str] = None
    captured_results = []
    try:
        with (
            redirect_stdout(output),
            redirect_stderr(errors),
            prompt.confirm_backend(_decline),
            prompt.secret_backend(_deny_secret),
            cancel.capture_subprocess_output(output.write),
            capture_result() as captured_results,
        ):
            if not callable(entry):
                raise TypeError(f"'{name}' does not point to a runnable tool")
            result = entry()
            code = exit_code(result)
    except SystemExit as exc:
        value = exc.code
        code = value if isinstance(value, int) else (0 if value is None else 1)
    except KeyboardInterrupt:
        code = 130
        error = "Operation cancelled by user"
    except Exception as exc:  # pragma: no cover - defensive boundary
        code = 1
        error = str(exc) or exc.__class__.__name__
    finally:
        sys.argv = old_argv

    text = output.getvalue()
    stderr = errors.getvalue().strip()
    payload: dict[str, object] = {
        "tool": name,
        "ok": code == 0,
        "exit_code": code,
        "output": text,
    }
    if captured_results:
        structured = captured_results[-1].to_payload()
        for key, value in structured.items():
            if key == "error" and (stderr or error):
                continue
            payload[key] = value
    if stderr:
        payload["error"] = stderr
    elif error:
        payload["error"] = error
    _print_json(payload, code)


def main(argv: Optional[List[str]] = None) -> None:
    """Entry point for the `atools` command."""
    args = list(sys.argv[1:] if argv is None else argv)
    json_mode, args = _json_requested(args)

    if not args or args[0] in ("-h", "--help", "--list", "-l", "help", "list"):
        if json_mode:
            _print_json({"tools": available_tools()}, 0)
        _print_catalogue()
        raise SystemExit(0)

    name, rest = args[0], args[1:]
    if name in ("completions", "completion"):
        from automation_tools.cli.completions import SUPPORTED_SHELLS, generate_completion

        if not rest or rest[0] in ("-h", "--help"):
            hint = (
                "Usage: atools completions <bash|zsh|fish>\n"
                "  bash: eval \"$(atools completions bash)\"\n"
                "  zsh:  eval \"$(atools completions zsh)\"\n"
                "  fish: atools completions fish | source"
            )
            if json_mode:
                _print_json({"ok": True, "exit_code": 0, "shells": list(SUPPORTED_SHELLS), "output": hint}, 0)
            console.print(hint)
            raise SystemExit(0)

        shell = rest[0]
        try:
            script = generate_completion(shell)
        except ValueError as exc:
            if json_mode:
                _print_json({"tool": "completions", "ok": False, "exit_code": 2,
                             "output": "", "error": str(exc)}, 2)
            print_error(str(exc))
            raise SystemExit(2) from None
        if json_mode:
            _print_json({"tool": "completions", "ok": True, "exit_code": 0,
                         "shell": shell.lower(), "script": script, "output": script}, 0)
        sys.stdout.write(script)
        raise SystemExit(0)

    if name in ("preset", "presets", "pipeline", "watch"):
        from automation_tools.cli.workflows import (
            run_pipeline_command,
            run_preset_command,
            run_watch_command,
        )

        setup_logger()
        load_environment()
        canonical = "preset" if name in ("preset", "presets") else name
        handler = {
            "preset": run_preset_command,
            "pipeline": run_pipeline_command,
            "watch": run_watch_command,
        }[canonical]
        old_soft_wrap = console.soft_wrap
        console.soft_wrap = json_mode or not console.is_terminal
        old_argv = sys.argv
        sys.argv = [f"atools {canonical}"] + rest
        try:
            if json_mode:
                _run_json(canonical, lambda: handler(rest), rest)
            raise SystemExit(exit_code(handler(rest)))
        except KeyboardInterrupt:
            console.print()
            raise SystemExit(130) from None
        finally:
            sys.argv = old_argv
            console.soft_wrap = old_soft_wrap

    if name not in available_tools():
        if json_mode:
            close = difflib.get_close_matches(name, available_tools(), n=3)
            hint = f"Unknown tool '{name}'."
            if close:
                hint += f" Did you mean: {', '.join(close)}?"
            _print_json({"tool": name, "ok": False, "exit_code": 2,
                         "output": "", "error": hint}, 2)
        print_error(f"There is no tool called '{name}'.")
        close = difflib.get_close_matches(name, available_tools(), n=3)
        if close:
            console.print(f"[dim]Did you mean: {', '.join(close)}?[/dim]")
        console.print(f"[dim]{escape(USAGE)}[/dim]")
        raise SystemExit(2)

    setup_logger()
    load_environment()
    try:
        module = importlib.import_module(f"automation_tools.tools.{name}")
    except ModuleNotFoundError as exc:
        spec = TOOLS_BY_SLUG.get(name)
        msg = (
            missing_extra_message(spec.extra, exc.name)
            if spec and spec.extra
            else f"Missing dependency '{exc.name}' required by '{name}'."
        )
        if json_mode:
            _print_json({"tool": name, "ok": False, "exit_code": 1,
                         "output": "", "error": msg}, 1)
        print_error(msg)
        raise SystemExit(1) from None

    entry = getattr(module, "main", None)
    if entry is None:
        msg = f"'{name}' has no command line of its own; use the menu instead."
        if json_mode:
            _print_json({"tool": name, "ok": False, "exit_code": 2,
                         "output": "", "error": msg}, 2)
        print_error(msg)
        raise SystemExit(2)

    # Output headed for another program should not be hard-wrapped at rich's
    # default 80 columns: it cuts long paths in two.
    old_soft_wrap = console.soft_wrap
    console.soft_wrap = json_mode or not console.is_terminal

    # The tool parses sys.argv itself, so the program name has to read like the
    # command the user actually typed for its --help to make sense.
    old_argv = sys.argv
    sys.argv = [f"atools {name}"] + rest
    try:
        if json_mode:
            _run_json(name, entry, rest)
        result = entry()
        # A tool's main() either raises SystemExit itself or returns a
        # bool/int. Both are turned into an exit status here, so a run from
        # the console script never reports success for a failed run.
        raise SystemExit(exit_code(result))
    except KeyboardInterrupt:
        console.print()
        raise SystemExit(130) from None
    finally:
        sys.argv = old_argv
        console.soft_wrap = old_soft_wrap


if __name__ == "__main__":
    main()
