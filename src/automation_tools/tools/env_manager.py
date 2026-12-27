from __future__ import annotations

import os
import re
from typing import List, Optional, Tuple

from automation_tools.core import fs
from automation_tools.core.cli import ArgumentParser, run_cli
from automation_tools.core.logger import console, print_error, print_step, print_warning
from automation_tools.core.result import ToolResult, record_result

# Generate a .env.example template, find .env files that should never be
# committed, and check a .env against its template.
#
# Exit contract:
#   generate → True when the template was written.
#   validate → True only when the .env matches the template. Here the verdict is
#              the result, so it is what drives the exit code.
#   scan     → True when the scan completed. Finding .env files is the expected
#              output of the report, not a failure.

# Skipped when scanning: vendored trees are full of other people's .env files.
IGNORE_DIRS = {"node_modules", "venv", ".venv", "__pycache__", ".git", "env"}

# Templates that are intentionally committed and should never be flagged by scan.
_SAFE_ENV_TEMPLATES = frozenset({
    ".env.example",
    ".env.sample",
    ".env.template",
    ".env.dist",
})

# `# KEY=value` / `#export KEY=value`: a commented-out assignment, keeping the
# part up to and including the '='. Prose comments do not match: the first word
# after the '#' has to be followed straight by '='.
_COMMENTED_ASSIGNMENT = re.compile(r"^(\s*#\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_.-]*\s*=).*$")
_EXPORT_PREFIX = re.compile(r"^export\s+")


def _has_unclosed_quote(value: str) -> Optional[str]:
    """Returns the opening quote char (``\"`` or ``'``) if ``value`` starts a multi-line quote."""
    stripped = value.lstrip()
    if not stripped or stripped[0] not in ('"', "'"):
        return None
    quote = stripped[0]
    escaped = False
    for ch in stripped[1:]:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote == '"':
            escaped = True
            continue
        if ch == quote:
            return None
    return quote


def _line_closes_quote(line: str, quote: str) -> bool:
    """True when ``line`` contains an unescaped closing ``quote``."""
    escaped = False
    for ch in line:
        if escaped:
            escaped = False
            continue
        if ch == "\\" and quote == '"':
            escaped = True
            continue
        if ch == quote:
            return True
    return False


def _parse_env_file(filepath: str) -> List[Tuple[Optional[str], Optional[str], str]]:
    """Parses a .env file into (key, value, original_line) tuples.

    Comments, blank lines and anything without an '=' come back with key and
    value set to None, so the original line can still be reproduced verbatim.
    Multi-line quoted values (such as PEM private keys or JSON credentials) are
    folded into their owning key's value so continuation lines are never
    treated as comments or leaked verbatim into generated templates.
    Leading ``export `` prefixes are stripped from the logical key name.
    """
    lines_parsed: List[Tuple[Optional[str], Optional[str], str]] = []
    try:
        with open(filepath, "r", encoding="utf-8") as f:
            raw_lines = [line.rstrip("\r\n") for line in f]
    except OSError as e:
        print_error(f"Failed to read {filepath}: {e}")
        return []

    i = 0
    total = len(raw_lines)
    while i < total:
        original = raw_lines[i]
        stripped = original.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            lines_parsed.append((None, None, original))
            i += 1
            continue

        raw_key, raw_val = stripped.split("=", 1)
        clean_key = _EXPORT_PREFIX.sub("", raw_key.strip()).strip()
        val_parts = [raw_val.strip()]
        open_quote = _has_unclosed_quote(raw_val)
        while open_quote is not None and i + 1 < total:
            i += 1
            cont = raw_lines[i]
            val_parts.append(cont)
            if _line_closes_quote(cont, open_quote):
                open_quote = None
        lines_parsed.append((clean_key, "\n".join(val_parts), original))
        i += 1

    return lines_parsed


def generate_example(env_path: str, out_path: Optional[str] = None) -> bool:
    """Writes a copy of `env_path` with every value blanked out."""
    print_step(f"Generating template from '{env_path}'...")
    parsed = _parse_env_file(env_path)
    if not parsed:
        print_warning("No readable content found or file is empty.")
        record_result(ToolResult(ok=False, error="No readable content found or file is empty."))
        return False

    if not out_path:
        out_path = env_path + ".example"

    if os.path.abspath(out_path) == os.path.abspath(env_path):
        msg = "Output path cannot be the same as the source .env file (would wipe live values)."
        print_error(msg)
        record_result(ToolResult(ok=False, error=msg))
        return False

    out_lines: List[str] = []
    keys_found: List[str] = []
    for key, _val, original in parsed:
        if key is not None:
            prefix = "export " if _EXPORT_PREFIX.match(original.lstrip()) else ""
            out_lines.append(f"{prefix}{key}=")
            keys_found.append(key)
        else:
            # A commented-out assignment is usually an old or alternative
            # value, which is exactly the secret a committed template must not
            # carry. Keep the key as documentation, drop the value.
            match = _COMMENTED_ASSIGNMENT.match(original)
            out_lines.append(match.group(1) if match else original)

    try:
        with fs.atomic_write(out_path, mode="w", encoding="utf-8") as f:
            f.write("\n".join(out_lines) + "\n")
    except OSError as e:
        print_error(f"Failed to write template: {e}")
        record_result(ToolResult(ok=False, error=str(e)))
        return False

    console.print(f"[bold green]✓ Successfully created template with {len(keys_found)} keys.[/]")
    console.print(f"[dim]Saved to: {out_path}[/dim]")
    record_result(ToolResult(
        ok=True,
        data={"action": "generate", "keys": keys_found, "count": len(keys_found)},
        files=[out_path],
    ))
    return True


def _is_exposed_env_filename(name: str) -> bool:
    """True when a filename looks like a real dotenv file rather than a template."""
    lower = name.lower()
    if lower in _SAFE_ENV_TEMPLATES:
        return False
    if lower.endswith((".example", ".sample", ".template", ".dist")):
        return False
    return lower == ".env" or lower.startswith(".env.") or lower.endswith(".env")


def scan_envs(directory: str) -> bool:
    """Reports every .env-style file under `directory`, skipping vendored trees."""
    print_step(f"Scanning '{directory}' for exposed .env files...")
    found_files: List[str] = []

    for full in fs.walk_files(directory, excludes=list(IGNORE_DIRS)):
        name = os.path.basename(full)
        if _is_exposed_env_filename(name):
            found_files.append(full)

    if not found_files:
        console.print("[green]✓ No exposed .env files found in the scanned paths.[/green]")
        record_result(ToolResult(ok=True, data={"action": "scan", "count": 0}, files=[]))
        return True

    console.print(f"\n[bold red]⚠ Found {len(found_files)} potential environment files:[/]")
    for f in found_files:
        console.print(f"  [dim]•[/] {f}")
    console.print("\n[dim]Make sure these files are included in your .gitignore![/dim]")
    record_result(ToolResult(
        ok=True,
        data={"action": "scan", "count": len(found_files)},
        files=found_files,
    ))
    return True


def validate_env(env_path: str, example_path: str) -> bool:
    """Compares the keys in `env_path` against `example_path`."""
    print_step(f"Validating '{env_path}' against '{example_path}'...")

    env_parsed = _parse_env_file(env_path)
    example_parsed = _parse_env_file(example_path)

    if not example_parsed:
        print_error("Example file could not be read or is empty.")
        record_result(ToolResult(ok=False, error="Example file could not be read or is empty."))
        return False

    env_keys = {k for k, _v, _orig in env_parsed if k is not None}
    example_keys = {k for k, _v, _orig in example_parsed if k is not None}

    missing_keys = sorted(example_keys - env_keys)
    extra_keys = sorted(env_keys - example_keys)

    if not missing_keys and not extra_keys:
        console.print("[bold green]✓ The .env file is fully synchronized with the template.[/]")
        record_result(ToolResult(
            ok=True,
            data={"action": "validate", "missing_keys": [], "extra_keys": []},
        ))
        return True

    if missing_keys:
        console.print("\n[bold red]✗ Missing keys in your .env:[/]")
        for k in missing_keys:
            console.print(f"  [dim]-[/] {k}")

    if extra_keys:
        console.print("\n[bold yellow]⚠ Extra keys in your .env (not in template):[/]")
        for k in extra_keys:
            console.print(f"  [dim]+[/] {k}")

    record_result(ToolResult(
        ok=False,
        data={"action": "validate", "missing_keys": missing_keys, "extra_keys": extra_keys},
    ))
    return False


def run_env_manager(
    action: str,
    target_path: str,
    example_path: Optional[str] = None,
    out_path: Optional[str] = None,
) -> bool:
    """Dispatches to the requested action. See the module docstring for the contract."""
    if not os.path.exists(target_path):
        print_error(f"Path '{target_path}' does not exist.")
        return False

    if action == "generate":
        if not os.path.isfile(target_path):
            print_error("Target path must be a file to generate a template.")
            return False
        return generate_example(target_path, out_path)

    if action == "scan":
        if not os.path.isdir(target_path):
            print_error("Target path must be a directory to scan.")
            return False
        return scan_envs(target_path)

    if action == "validate":
        if not os.path.isfile(target_path):
            print_error("Target path must be a file to validate.")
            return False
        if not example_path or not os.path.exists(example_path):
            print_error("A valid template/example path is required for validation.")
            return False
        return validate_env(target_path, example_path)

    print_error(f"Unknown action: {action}")
    return False


def main() -> None:
    """CLI entry point for the Dotenv Manager."""
    parser = ArgumentParser(description="Dotenv & Config Manager")
    parser.add_argument("action", choices=["generate", "scan", "validate"], help="Action to perform")
    parser.add_argument("target_path", help="Path to a .env file or directory (for scanning)")
    parser.add_argument("--example", help="Path to .env.example (required for validate)")
    parser.add_argument("--out", help="Output path for the generated template (for generate)")

    args = parser.parse_args()
    run_cli(lambda: run_env_manager(args.action, args.target_path, args.example, args.out))


if __name__ == "__main__":
    main()
