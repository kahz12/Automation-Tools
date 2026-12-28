import os
from automation_tools.core import cancel
from automation_tools.core.cli import ArgumentParser
import re
from re import Pattern
from typing import List, Optional, TextIO

from rich.markup import escape

from automation_tools.core import fs
from automation_tools.core.logger import console, print_error, print_step, print_warning

# Matches beyond this are still written to the report file, just not echoed to
# the console; a million-hit scan should not scroll for an hour.
MAX_CONSOLE_MATCHES = 100


def _compile_patterns(keywords: str, use_regex: bool, ignore_case: bool) -> "Optional[List[Pattern[str]]]":
    """The regexes to search for, or None if one is invalid (the error is printed).

    Keywords are matched literally; with use_regex the whole string is one pattern.
    """
    patterns = [keywords] if use_regex else [kw.strip() for kw in keywords.split(",") if kw.strip()]
    flags = re.IGNORECASE if ignore_case else 0
    compiled = []
    for pat in patterns:
        try:
            compiled.append(re.compile(pat if use_regex else re.escape(pat), flags))
        except re.error as e:
            print_error(f"Invalid regex '{escape(pat)}': {escape(str(e))}")
            return None
    return compiled


def _echo_match(line_num: int, line: str, shown: int) -> int:
    """Prints a match while under MAX_CONSOLE_MATCHES, then a single notice. Returns the new count."""
    if shown < MAX_CONSOLE_MATCHES:
        console.print(f"  [dim]Line {line_num}:[/] {escape(line[:200])}")
    elif shown == MAX_CONSOLE_MATCHES:
        console.print("  [dim]... more matches hidden here; see the full report.[/]")
    else:
        return shown
    return shown + 1


def _scan_file(file_path: str, regexes: "List[Pattern[str]]", report: Optional[TextIO]) -> int:
    """Streams one file, echoing and recording its matches. Returns how many it had.

    A read error is reported and ends this file; the matches found before it still count.
    """
    matches = 0
    shown = 0
    try:
        with open(file_path, encoding="utf-8", errors="replace") as f:
            for line_num, line in enumerate(f, 1):
                cancel.check()
                line = line.strip()
                # One hit per line, no matter how many patterns match it.
                if not any(regex.search(line) for regex in regexes):
                    continue
                if matches == 0:
                    console.print(f"[bold #a78bfa]📄 {escape(file_path)}[/]")
                    if report:
                        report.write(f"--- {file_path} ---\n")
                matches += 1
                shown = _echo_match(line_num, line, shown)
                if report:
                    report.write(f"Line {line_num}: {line}\n")
    except OSError as e:
        print_warning(f"Could not read {escape(file_path)}: {escape(str(e))}")
        return matches

    if matches:
        console.print(f"  [dim]({matches} match(es) in this file)[/]\n")
        if report:
            report.write(f"({matches} matches)\n\n")
    return matches


def run_log_analyzer(
    path: str,
    keywords: str,
    use_regex: bool = False,
    ignore_case: bool = True,
    out_path: Optional[str] = None
) -> bool:
    """Scans a log file, or a directory of them, for keywords or regex patterns.

    True when the scan ran to completion; finding zero matches still counts as
    success. False when it could not run at all: a bad path, no patterns, an
    invalid regex, nothing to scan, or an unwritable report destination.
    """
    if not os.path.exists(path):
        print_error(f"Path '{escape(path)}' does not exist.")
        return False
    if not keywords:
        print_error("You must provide at least one keyword or regex pattern to search for.")
        return False

    regexes = _compile_patterns(keywords, use_regex, ignore_case)
    if regexes is None:
        return False

    if os.path.isfile(path):
        files_to_scan = [path]
    else:
        print_step(f"Scanning directory '{escape(path)}' for .log files...")
        files_to_scan = list(fs.walk_files(path, extensions=(".log",)))
    if not files_to_scan:
        print_warning("No .log files found to analyze.")
        return False

    print_step(f"Analyzing {len(files_to_scan)} file(s) for {len(regexes)} pattern(s)...")

    # Open the report up front so a bad path fails before a long scan, and so
    # matches can be streamed straight to disk instead of piling up in memory.
    report: Optional[TextIO] = None
    if out_path:
        try:
            report = open(out_path, "w", encoding="utf-8")  # noqa: SIM115
        except OSError as e:
            print_error(f"Error saving report to {escape(out_path)}: {escape(str(e))}")
            return False

    console.print(f"\n[cyan]{'='*50}[/cyan]")
    console.print("[bold]LOG ANALYSIS REPORT[/bold]")
    console.print(f"[cyan]{'='*50}[/cyan]\n")

    total_matches = 0
    try:
        if report:
            report.write("LOG ANALYSIS REPORT\n\n")
        for file_path in files_to_scan:
            total_matches += _scan_file(file_path, regexes, report)

        # The total is only known once every file has been streamed through.
        if total_matches == 0:
            console.print("[green]✓ No matches found for the given keywords.[/green]")
        console.print(f"[cyan]{'='*50}[/cyan]")
        console.print(f"[dim]Total matches found: {total_matches}[/dim]")
        if report:
            report.write(f"Total matches found: {total_matches}\n")
    except cancel.Cancelled:
        # What was written is real, but it must not pass for a whole scan.
        if report:
            report.write("Scan cancelled: this report is incomplete.\n")
        raise
    finally:
        if report:
            report.close()

    if out_path:
        console.print(f"[dim]Full report saved to: {out_path}[/dim]")

    return True


def main() -> None:
    """CLI entry point for the Log Analyzer."""
    parser = ArgumentParser(description="Log Analyzer - Scan logs for errors or patterns")
    parser.add_argument("path", help="Path to a .log file or directory containing .log files")
    parser.add_argument("--keywords", required=True, help="Comma-separated keywords, or a regex pattern")
    parser.add_argument("--regex", action="store_true", help="Treat keywords as a single regex pattern")
    parser.add_argument("--case-sensitive", action="store_true", help="Make search case sensitive")
    parser.add_argument("--out", help="Save the full report to this file")
    
    args = parser.parse_args()
    
    from automation_tools.core.cli import run_cli

    run_cli(lambda: run_log_analyzer(
        path=args.path,
        keywords=args.keywords,
        use_regex=args.regex,
        ignore_case=not args.case_sensitive,
        out_path=args.out,
    ))

if __name__ == "__main__":
    main()
