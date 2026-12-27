import csv
import json
import os
from typing import Any, Dict, Iterable, Sequence

from automation_tools.core.fs import atomic_write
from automation_tools.core.logger import print_error, print_success

# The CSV and JSON report writers every tool shares, so they all catch the same
# errors, guard against the same spreadsheet formula injection, and tell the
# user the same thing when a report cannot be written.


_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sanitize_csv_cell(value: Any) -> Any:
    """Prevents CSV formula injection in spreadsheet applications when a text cell starts with a formula trigger."""
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return f"'{value}"
    return value


def export_rows(out_path: str, header: Sequence[str], rows: Iterable[Sequence[Any]]) -> bool:
    """Writes a report as CSV atomically. Returns whether it actually got there.

    `newline=""` is not decoration: without it the csv module's own line ending
    is written on top of the platform's and every other row comes out blank on
    Windows.
    """
    try:
        with atomic_write(out_path, mode="w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle)
            writer.writerow(list(header))
            for row in rows:
                writer.writerow([_sanitize_csv_cell(cell) for cell in row])
    except OSError as e:
        print_error(f"Could not export report: {e}")
        return False
    print_success(f"Report exported to: {out_path}")
    return True


def export_json(out_path: str, payload: Dict[str, Any]) -> bool:
    """Writes a report as JSON atomically, for the tools that offer both."""
    try:
        with atomic_write(out_path, mode="w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
    except (OSError, TypeError) as e:
        print_error(f"Could not export report: {e}")
        return False
    print_success(f"Report exported to: {out_path}")
    return True


def is_csv(out_path: str) -> bool:
    """Whether a destination asks for CSV rather than JSON, by extension."""
    return os.path.splitext(out_path)[1].lower() == ".csv"
