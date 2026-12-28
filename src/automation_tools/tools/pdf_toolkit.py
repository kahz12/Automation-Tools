import os
from typing import List, Optional

from automation_tools.core import cancel, fs, prompt
from automation_tools.core.cli import ArgumentParser, run_cli
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.registry import missing_extra_message
from automation_tools.core.result import ToolResult, record_result

# Manipulate existing PDF files: merge, split, extract pages, rotate, and
# encrypt / decrypt. Built entirely on `pypdf` (pure Python, no external
# binaries), so it runs the same on Linux, Windows and Termux/Android.

try:
    from pypdf import PdfReader, PdfWriter
    HAS_PYPDF = True
except ImportError:
    HAS_PYPDF = False


# ── helpers ──────────────────────────────────────────────────────────────────
def _require_pypdf() -> bool:
    if not HAS_PYPDF:
        print_error(missing_extra_message("pdf", "pypdf"))
        return False
    return True


def _resolve_out(input_path: str, suffix: str) -> str:
    """Build a default output path next to the input: 'file_<suffix>.pdf'."""
    base, _ = os.path.splitext(input_path)
    return f"{base}_{suffix}.pdf"


def _confirm_overwrite(path: str) -> bool:
    """Ask before clobbering an existing file (modal in the TUI, prompt in CLI)."""
    if not os.path.exists(path):
        return True
    return prompt.confirm(f"'{path}' already exists. Overwrite it?", default=False)


def _open_reader(path: str) -> Optional["PdfReader"]:
    """Open a PDF, transparently unlocking files with an empty password."""
    if not os.path.isfile(path):
        print_error(f"Not a file: '{path}'")
        return None
    try:
        reader = PdfReader(path)
        if reader.is_encrypted and not reader.decrypt(""):
            print_error(
                f"'{path}' is password-protected. Use the Decrypt action first."
            )
            return None
        return reader
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception as e:
        print_error(f"Could not read '{path}': {e}")
        return None


def _parse_pages(spec: str, total: int) -> List[int]:
    """Turn a 1-based spec like '1-3,5,8-10' into ordered, de-duped 0-based indices."""
    indices: List[int] = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            start, end = int(a), int(b)
            if start > end:
                start, end = end, start
            page_numbers: List[int] = list(range(start, end + 1))
        else:
            page_numbers = [int(part)]
        for n in page_numbers:
            if not (1 <= n <= total):
                raise ValueError(f"page {n} is out of range (document has {total} pages)")
            if (n - 1) not in indices:
                indices.append(n - 1)
    if not indices:
        raise ValueError("no pages selected")
    return indices


def _write(writer: "PdfWriter", output_path: str) -> bool:
    """Writes atomically so `--out == input_path` never truncates the source before reading."""
    try:
        with fs.atomic_write(output_path, mode="wb") as fh:
            writer.write(fh)
        record_result(ToolResult(ok=True, files=[output_path]))
        return True
    except OSError as e:
        print_error(f"Could not write '{output_path}': {e}")
        return False


# ── operations ───────────────────────────────────────────────────────────────
def run_pdf_merge(inputs: str, output_path: str) -> bool:
    """Merge several PDFs into one. `inputs` is a folder or a comma-separated list."""
    if not _require_pypdf():
        return False
    if os.path.isdir(inputs):
        files = sorted(
            os.path.join(inputs, f)
            for f in os.listdir(inputs)
            if f.lower().endswith(".pdf") and os.path.isfile(os.path.join(inputs, f))
        )
    else:
        files = [p.strip() for p in inputs.split(",") if p.strip()]

    if len(files) < 2:
        print_error("Provide at least two PDF files (or a folder containing them).")
        return False
    if not output_path:
        print_error("An output path is required for merging.")
        return False
    if not output_path.lower().endswith(".pdf"):
        output_path += ".pdf"
    if not _confirm_overwrite(output_path):
        print_warning("Cancelled.")
        return False

    writer = PdfWriter()
    merged = 0
    for path in files:
        cancel.check()
        reader = _open_reader(path)
        if reader is None:
            return False
        writer.append(reader)
        merged += 1
        print_step(f"Added '{path}' ({len(reader.pages)} pages)")

    if _write(writer, output_path):
        print_success(f"Merged {merged} files → '{output_path}'")
        return True
    return False


def run_pdf_split(input_path: str, output_dir: Optional[str] = None) -> bool:
    """Split a PDF into one file per page inside an output folder."""
    if not _require_pypdf():
        return False
    reader = _open_reader(input_path)
    if reader is None:
        return False

    out_dir = output_dir or (os.path.splitext(input_path)[0] + "_pages")
    os.makedirs(out_dir, exist_ok=True)
    total = len(reader.pages)
    pad = max(3, len(str(total)))

    print_step(f"Splitting {total} pages into '{out_dir}'…")
    written = 0
    for i, page in enumerate(reader.pages, 1):
        cancel.check()
        writer = PdfWriter()
        writer.add_page(page)
        out = os.path.join(out_dir, f"page_{i:0{pad}d}.pdf")
        if _write(writer, out):
            console.print(f"  → {out}")
            written += 1

    print_success(f"{written}/{total} page(s) written to '{out_dir}'")
    return written == total


def run_pdf_extract(input_path: str, pages: str, output_path: Optional[str] = None) -> bool:
    """Build a new PDF from selected pages (1-based spec, e.g. '1-3,5,8-10')."""
    if not _require_pypdf():
        return False
    reader = _open_reader(input_path)
    if reader is None:
        return False

    try:
        indices = _parse_pages(pages, len(reader.pages))
    except ValueError as e:
        print_error(f"Invalid page selection: {e}")
        return False

    out = output_path or _resolve_out(input_path, "extract")
    if not _confirm_overwrite(out):
        print_warning("Cancelled.")
        return False

    writer = PdfWriter()
    for idx in indices:
        cancel.check()
        writer.add_page(reader.pages[idx])
    if _write(writer, out):
        print_success(f"Extracted {len(indices)} page(s) → '{out}'")
        return True
    return False


def run_pdf_rotate(
    input_path: str,
    angle: int,
    pages: Optional[str] = None,
    output_path: Optional[str] = None,
) -> bool:
    """Rotate pages clockwise by 90/180/270 degrees (all pages, or a 1-based spec)."""
    if not _require_pypdf():
        return False
    if angle % 90 != 0:
        print_error("Angle must be a multiple of 90 (90, 180 or 270).")
        return False
    reader = _open_reader(input_path)
    if reader is None:
        return False

    total = len(reader.pages)
    if pages:
        try:
            targets = set(_parse_pages(pages, total))
        except ValueError as e:
            print_error(f"Invalid page selection: {e}")
            return False
    else:
        targets = set(range(total))

    out = output_path or _resolve_out(input_path, "rotated")
    if not _confirm_overwrite(out):
        print_warning("Cancelled.")
        return False

    writer = PdfWriter()
    for i, page in enumerate(reader.pages):
        cancel.check()
        if i in targets:
            page.rotate(angle)
        writer.add_page(page)
    if _write(writer, out):
        print_success(f"Rotated {len(targets)} page(s) by {angle}° → '{out}'")
        return True
    return False


def run_pdf_encrypt(input_path: str, password: str, output_path: Optional[str] = None) -> bool:
    """Password-protect a PDF (AES-256 when available)."""
    if not _require_pypdf():
        return False
    if not password:
        print_error("A password is required to encrypt.")
        return False
    reader = _open_reader(input_path)
    if reader is None:
        return False

    out = output_path or _resolve_out(input_path, "encrypted")
    if not _confirm_overwrite(out):
        print_warning("Cancelled.")
        return False

    writer = PdfWriter()
    writer.append(reader)
    # AES-256 only, with no fallback to pypdf's weaker default cipher: if
    # cryptography is not installed (e.g. `[pdf]` without `[crypto]`), report a
    # clear dependency hint instead of letting pypdf.errors.DependencyError crash.
    try:
        writer.encrypt(user_password=password, algorithm="AES-256")
    except Exception as e:
        if "cryptography" in str(e).lower():
            print_error(missing_extra_message("crypto", "cryptography"))
        else:
            print_error(f"Could not encrypt PDF: {e}")
        return False
    if _write(writer, out):
        print_success(f"Encrypted → '{out}'")
        print_warning("Keep the password safe — there is no way to recover it.")
        return True
    return False


def run_pdf_decrypt(input_path: str, password: str, output_path: Optional[str] = None) -> bool:
    """Remove protection from a PDF given its current password."""
    if not _require_pypdf():
        return False
    if not os.path.isfile(input_path):
        print_error(f"Not a file: '{input_path}'")
        return False
    try:
        reader = PdfReader(input_path)
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception as e:
        print_error(f"Could not read '{input_path}': {e}")
        return False

    if not reader.is_encrypted:
        print_warning("This PDF is not encrypted — nothing to do.")
        return False
    try:
        unlocked = bool(reader.decrypt(password or ""))
    except Exception as e:
        if "cryptography" in str(e).lower():
            print_error(missing_extra_message("crypto", "cryptography"))
        else:
            print_error(f"Could not decrypt PDF: {e}")
        return False
    if not unlocked:
        print_error("Wrong password — could not unlock the PDF.")
        return False

    out = output_path or _resolve_out(input_path, "decrypted")
    if not _confirm_overwrite(out):
        print_warning("Cancelled.")
        return False

    writer = PdfWriter()
    writer.append(reader)
    if _write(writer, out):
        print_success(f"Decrypted → '{out}'")
        return True
    return False


# ── CLI ────────────────────────────────────────────────────────────────────────
def main() -> None:
    """Standalone entry point for the PDF Toolkit."""
    parser = ArgumentParser(description="Merge, split, extract, rotate, encrypt or decrypt PDFs.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_merge = sub.add_parser("merge", help="Merge several PDFs into one.")
    p_merge.add_argument("inputs", help="Folder, or comma-separated list of PDF files.")
    p_merge.add_argument("output", help="Output PDF path.")

    p_split = sub.add_parser("split", help="Split a PDF into one file per page.")
    p_split.add_argument("input", help="Input PDF path.")
    p_split.add_argument("--out-dir", help="Output folder (default: <name>_pages).")

    p_extract = sub.add_parser("extract", help="Extract selected pages into a new PDF.")
    p_extract.add_argument("input", help="Input PDF path.")
    p_extract.add_argument("pages", help="1-based selection, e.g. '1-3,5,8-10'.")
    p_extract.add_argument("--out", help="Output PDF path.")

    p_rotate = sub.add_parser("rotate", help="Rotate pages clockwise.")
    p_rotate.add_argument("input", help="Input PDF path.")
    p_rotate.add_argument("angle", type=int, choices=[90, 180, 270], help="90, 180 or 270.")
    p_rotate.add_argument("--pages", help="1-based selection (default: all pages).")
    p_rotate.add_argument("--out", help="Output PDF path.")

    p_enc = sub.add_parser("encrypt", help="Password-protect a PDF.")
    p_enc.add_argument("input", help="Input PDF path.")
    p_enc.add_argument("password", nargs="?", help="Password to set (prompted hidden if omitted).")
    p_enc.add_argument("--out", help="Output PDF path.")

    p_dec = sub.add_parser("decrypt", help="Remove protection from a PDF.")
    p_dec.add_argument("input", help="Input PDF path.")
    p_dec.add_argument("password", nargs="?", help="Current password (prompted hidden if omitted).")
    p_dec.add_argument("--out", help="Output PDF path.")

    for sub_parser in (p_merge, p_split, p_extract, p_rotate, p_enc, p_dec):
        sub_parser.add_argument(
            "-y", "--yes", action="store_true",
            help="Approve overwrite confirmations without prompting.",
        )

    args = parser.parse_args()

    def _run() -> bool:
        with prompt.auto_yes(args.yes):
            if args.command == "merge":
                return run_pdf_merge(args.inputs, args.output)
            if args.command == "split":
                return run_pdf_split(args.input, output_dir=args.out_dir)
            if args.command == "extract":
                return run_pdf_extract(args.input, args.pages, output_path=args.out)
            if args.command == "rotate":
                return run_pdf_rotate(args.input, args.angle, pages=args.pages, output_path=args.out)
            if args.command == "encrypt":
                pw = args.password if args.password is not None else prompt.get_secret("Password to set: ")
                if not pw:
                    return False
                return run_pdf_encrypt(args.input, pw, output_path=args.out)
            pw = args.password if args.password is not None else prompt.get_secret("PDF password: ")
            if not pw:
                return False
            return run_pdf_decrypt(args.input, pw, output_path=args.out)

    run_cli(_run)


if __name__ == "__main__":
    main()
