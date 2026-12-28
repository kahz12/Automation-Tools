from contextlib import suppress
import hashlib
import os
import queue
import re
import shutil
import subprocess  # nosec B404 - only runs fixed external tools with argument lists, never a shell
import threading
import time
from typing import Dict, List, Optional, Sequence, Tuple

from rich.table import Table

from automation_tools.core import cancel, fs, parallel
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.logger import (
    console,
    print_error,
    print_step,
    print_success,
    print_warning,
)
from automation_tools.core.report import export_rows
from automation_tools.core.result import ToolResult, record_result
from automation_tools.tools._flac_dsp import (
    AUTHENTIC,
    CORRUPT,
    FAILING,
    INCONCLUSIVE,
    TRANSCODED,
    UNREADABLE,
    UPSCALED,
    FlacReport,
    StreamInfo,
    _ANALYSIS_SECONDS,
    _BAND_HZ,
    _CD_BAND_EDGE,
    _CD_NYQUIST_HZ,
    _FLAC_MAGIC,
    _FLOOR_DB,
    _HIRES_DEFICIT_DB,
    _LOSSY_PROFILES,
    _PCM_FORMATS,
    _PLATEAU_BANDS,
    _PROFILE_TOL_HZ,
    _SILENCE_DB,
    _SLOPE_DB,
    _STREAMINFO_BYTES,
    _SWEEP_START_HZ,
    _TAIL_DEPTH_DB,
    _TAIL_FLAT_DB,
    _WALL_DB,
    _WALL_SPAN,
    _decide,
    band_edges,
    find_cutoff,
    hires_deficit,
    is_measurable,
    match_profile,
    read_streaminfo,
)

# Checks whether the audio inside a .flac is really lossless.
#
# `file_type` proves a file is a FLAC and `integrity` proves it has not
# changed. Neither can tell you the most common lie in a music library: an MP3
# that somebody decoded and re-encoded to FLAC. The container is honest, the
# bytes really are FLAC, but the audio lost everything the MP3 threw away
# years ago. It is bigger than the MP3 and sounds exactly the same.
#
# Pure header parsing and spectral analysis live in ``tools._flac_dsp`` and are
# re-exported here so callers can import the full API from this module alone.

DEFAULT_EXCLUDES = list(fs.DEFAULT_EXCLUDES)

# Long enough for a full decode of a long track on slow hardware, short enough
# that a wedged process does not hang a library scan forever.
_FFMPEG_TIMEOUT = 900

_VOLUME_RE = re.compile(
    r"Parsed_volumedetect_(\d+) @[^\]]*\]\s*mean_volume:\s*(-?[\d.]+) dB"
)

__all__ = [
    "AUTHENTIC",
    "CORRUPT",
    "DEFAULT_EXCLUDES",
    "FAILING",
    "FlacReport",
    "INCONCLUSIVE",
    "StreamInfo",
    "TRANSCODED",
    "UNREADABLE",
    "UPSCALED",
    "_ANALYSIS_SECONDS",
    "_BAND_HZ",
    "_CD_BAND_EDGE",
    "_CD_NYQUIST_HZ",
    "_FLAC_MAGIC",
    "_FLOOR_DB",
    "_HIRES_DEFICIT_DB",
    "_LOSSY_PROFILES",
    "_PCM_FORMATS",
    "_PLATEAU_BANDS",
    "_PROFILE_TOL_HZ",
    "_SILENCE_DB",
    "_SLOPE_DB",
    "_STREAMINFO_BYTES",
    "_SWEEP_START_HZ",
    "_TAIL_DEPTH_DB",
    "_TAIL_FLAT_DB",
    "_WALL_DB",
    "_WALL_SPAN",
    "_decide",
    "analyse",
    "band_edges",
    "band_energies",
    "export_reports",
    "ffmpeg_binary",
    "find_cutoff",
    "hires_deficit",
    "is_measurable",
    "main",
    "match_profile",
    "read_streaminfo",
    "run_flac_check",
    "scan",
    "verify_md5",
    "write_spectrogram",
]


# ── ffmpeg ───────────────────────────────────────────────────────────────────
def ffmpeg_binary() -> Optional[str]:
    """Path to ffmpeg if one is installed, else None."""
    return shutil.which("ffmpeg")


def band_energies(path: str, edges: Sequence[int], ffmpeg: str,
                  seconds: int = _ANALYSIS_SECONDS,
                  start: float = 0.0) -> Dict[Tuple[int, int], float]:
    """Mean level, in dBFS, of each band between consecutive `edges`.

    One decode feeds every band at once: `asplit` fans the stream out, each
    branch keeps a single band with a brick-wall filter, and volumedetect
    reports what survived. Running one ffmpeg per band instead would decode the
    same track eight times.
    """
    count = len(edges) - 1
    if count < 1:
        return {}

    labels = [f"a{i}" for i in range(count)]
    chains = ["asplit=%d%s" % (count, "".join(f"[{label}]" for label in labels))]
    for index, label in enumerate(labels):
        low, high = edges[index], edges[index + 1]
        chains.append(
            f"[{label}]firequalizer=gain='if(between(f,{low},{high}),0,-200)'"
            f":fft2=on,volumedetect[o{index}]"
        )

    command = [ffmpeg, "-hide_banner", "-nostats"]
    if start > 0:
        command += ["-ss", f"{start:.3f}"]
    command += ["-t", str(seconds), "-i", path, "-filter_complex", ";".join(chains)]
    for index in range(count):
        command += ["-map", f"[o{index}]", "-f", "null", "-"]

    try:
        finished = cancel.run(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
            timeout=_FFMPEG_TIMEOUT,
        )
    except (subprocess.SubprocessError, OSError):
        return {}

    stderr = finished.stderr.decode("utf-8", "replace")
    # ffmpeg numbers every filter in the graph, so the volumedetect instances
    # are 2, 4, 6 … with the firequalizers in between. Their order is the band
    # order; their numbers are not, so sort and zip rather than index.
    measured = {int(m.group(1)): float(m.group(2)) for m in _VOLUME_RE.finditer(stderr)}
    if len(measured) != count:
        return {}
    levels = [measured[key] for key in sorted(measured)]
    return {
        (edges[i], edges[i + 1]): levels[i] for i in range(count)
    }


def verify_md5(path: str, stream: StreamInfo, ffmpeg: str) -> Tuple[Optional[bool], int]:
    """Recomputes the stored checksum, and counts always-zero low bits.

    Both answers come out of the same decode because the expensive part is the
    decode, not the arithmetic. The low-bit count is what exposes a 16-bit
    recording padded out to 24: those bytes never change.

    Returns (matches, dead_low_bits); matches is None when it could not run.
    """
    pcm_format = _PCM_FORMATS.get(stream.bits)
    if pcm_format is None:
        return None, 0

    command = [ffmpeg, "-v", "error", "-i", path, "-f", pcm_format, "-"]
    stride = max(stream.bits // 8, 1)
    # FLAC stores an MD5 of the decoded audio: this is the format's own checksum.
    digest = hashlib.md5(usedforsecurity=False)
    low_bits = 0
    tail = b""

    # Reading the pipe on this thread could block forever before
    # ``wait(timeout)`` is ever reached, so a timeout alone would not protect
    # against a stuck ffmpeg. A small reader thread keeps this one free to
    # watch the deadline, and the bounded queue keeps memory flat (chunks are
    # consumed as they arrive).
    chunks: "queue.Queue[Optional[bytes]]" = queue.Queue(maxsize=4)
    reader_error: list[BaseException] = []

    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE,  # nosec B603 - ffmpeg with an argument list
                                    stderr=subprocess.DEVNULL)
        if process.stdout is None:  # Popen was called without stdout=PIPE
            raise RuntimeError("the process has no stdout pipe")
        stdout = process.stdout

        def _read_stdout() -> None:
            try:
                while True:
                    chunk = stdout.read(65536)
                    if not chunk:
                        break
                    chunks.put(chunk)
            except BaseException as exc:  # communicate the error to the caller
                reader_error.append(exc)
            finally:
                chunks.put(None)

        reader = threading.Thread(target=_read_stdout, daemon=True)
        reader.start()
        deadline = time.monotonic() + _FFMPEG_TIMEOUT
        while True:
            cancel.check()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                process.kill()
                process.wait()
                return None, 0
            try:
                chunk = chunks.get(timeout=min(remaining, 0.25))
            except queue.Empty:
                if process.poll() is not None:
                    # The reader may still be flushing the final bytes.
                    continue
                continue
            if chunk is None:
                break
            digest.update(chunk)
            if stride > 1:
                # Sample boundaries do not respect read boundaries, so carry
                # the partial sample over into the next chunk.
                buffered = tail + chunk
                usable = len(buffered) - (len(buffered) % stride)
                if stride == 4:
                    # 32-bit PCM can hide 16-bit padding across the two lowest bytes.
                    for offset in range(0, usable, 4):
                        low_bits |= buffered[offset] | (buffered[offset + 1] << 8)
                else:
                    for byte in buffered[:usable:stride]:
                        low_bits |= byte
                tail = buffered[usable:]
        if reader_error or process.wait(timeout=max(0.0, deadline - time.monotonic())) != 0:
            return None, 0
        reader.join(timeout=1)
    except (subprocess.SubprocessError, OSError, queue.Empty):
        with suppress(NameError, OSError, subprocess.SubprocessError):
            process.kill()  # type: ignore[possibly-undefined]
            process.wait()
        return None, 0
    except cancel.Cancelled:
        process.kill()
        process.wait()
        raise

    dead = 0
    if stride > 1:
        max_check = 16 if stride == 4 else 8
        while dead < max_check and not (low_bits >> dead) & 1:
            dead += 1
        if low_bits == 0:
            dead = max_check
    if not stream.md5:
        return None, dead
    return digest.hexdigest() == stream.md5, dead


def write_spectrogram(path: str, out_png: str, ffmpeg: str) -> bool:
    """Renders the spectrum to a PNG so a borderline verdict can be eyeballed."""
    command = [
        ffmpeg, "-v", "error", "-y", "-i", path,
        "-lavfi", "showspectrumpic=s=1024x512:mode=combined:legend=1:scale=log",
        out_png,
    ]
    try:
        finished = cancel.run(
            command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=_FFMPEG_TIMEOUT,
        )
    except (subprocess.SubprocessError, OSError):
        return False
    return finished.returncode == 0


# ── Single-file orchestration ────────────────────────────────────────────────
def analyse(path: str, ffmpeg: Optional[str] = None, check_md5: bool = True,
            seconds: int = _ANALYSIS_SECONDS,
            spectrogram_dir: Optional[str] = None,
            root_path: Optional[str] = None) -> FlacReport:
    """Runs every available check on one file and reaches a verdict."""
    stream = read_streaminfo(path)
    if stream is None:
        return FlacReport(path, UNREADABLE, notes=["Not a readable FLAC file."])

    report = FlacReport(path, INCONCLUSIVE, stream=stream)
    if ffmpeg is None:
        report.notes.append("ffmpeg not found: only the header could be read.")
        return report

    # Analyse the middle of the track. The opening seconds are often a fade-in
    # with no high frequencies in them at all.
    start = 0.0
    if stream.duration > seconds:
        start = (stream.duration - seconds) / 2

    edges = band_edges(stream.nyquist)
    energies = band_energies(path, edges, ffmpeg, seconds=seconds, start=start)
    if not energies:
        report.status = UNREADABLE
        report.notes.append("ffmpeg could not analyse the audio.")
        return report

    report.measurable = is_measurable(energies)
    report.cutoff_hz, report.floor_observed = find_cutoff(energies)
    report.hires_deficit_db = hires_deficit(energies)

    if check_md5:
        report.md5_ok, report.dead_low_bits = verify_md5(path, stream, ffmpeg)
        if not stream.md5:
            report.notes.append("No checksum stored in this file to verify.")

    if spectrogram_dir:
        if root_path and os.path.isdir(root_path):
            rel = os.path.relpath(path, root_path)
            rel_stem = os.path.splitext(rel)[0].replace(os.sep, "__")
            if os.altsep:
                rel_stem = rel_stem.replace(os.altsep, "__")
            out_png = os.path.join(spectrogram_dir, f"{rel_stem}.png")
        else:
            stem = os.path.splitext(os.path.basename(path))[0]
            out_png = os.path.join(spectrogram_dir, f"{stem}.png")
        if write_spectrogram(path, out_png, ffmpeg):
            report.notes.append(f"Spectrogram: {out_png}")
        else:
            report.notes.append("Spectrogram could not be rendered.")

    _decide(report)
    return report


# ── Scanning ─────────────────────────────────────────────────────────────────
def scan(path: str, recursive: bool = True, excludes: Optional[List[str]] = None,
         ffmpeg: Optional[str] = None, check_md5: bool = True,
         seconds: int = _ANALYSIS_SECONDS,
         spectrogram_dir: Optional[str] = None,
         workers: int = 1,
         progress_callback: Optional[parallel.ProgressFn] = None) -> List[FlacReport]:
    """Analyses one file, or every .flac under a folder."""
    patterns = list(DEFAULT_EXCLUDES) + list(excludes or [])
    files = list(fs.walk_files(path, recursive=recursive, excludes=patterns,
                               extensions=(".flac",)))
    return parallel.map_concurrent(
        files,
        lambda full: analyse(
            full, ffmpeg=ffmpeg, check_md5=check_md5, seconds=seconds,
            spectrogram_dir=spectrogram_dir, root_path=path,
        ),
        workers=workers,
        progress_callback=progress_callback,
        label="Checking FLAC",
    )


# ── Reporting ────────────────────────────────────────────────────────────────
_STATUS_STYLE = {
    AUTHENTIC:    ("[green]✓ Authentic[/green]", "green"),
    TRANSCODED:   ("[red]✗ Transcoded from lossy[/red]", "red"),
    UPSCALED:     ("[red]✗ Upscaled format[/red]", "red"),
    CORRUPT:      ("[red]✗ Checksum mismatch[/red]", "red"),
    INCONCLUSIVE: ("[yellow]? Inconclusive[/yellow]", "yellow"),
    UNREADABLE:   ("[dim]· Unreadable[/dim]", "dim"),
}


def _print_summary(reports: List[FlacReport]) -> Dict[str, int]:
    counts = {status: 0 for status in _STATUS_STYLE}
    for report in reports:
        counts[report.status] += 1

    table = Table(title="FLAC authenticity report", header_style="bold cyan")
    table.add_column("Result")
    table.add_column("Files", justify="right")
    for status, (label, _) in _STATUS_STYLE.items():
        table.add_row(label, str(counts[status]))
    console.print(table)
    return counts


def _display_path(path: str, root: str) -> str:
    """The path as the user thinks of it: relative to the folder they scanned.

    A music library is nested three deep and lives under a long absolute path.
    "Artist/Album/03 Track.flac" identifies the file; the same name preceded by
    sixty characters of prefix wraps over three lines and identifies nothing.
    """
    if os.path.isdir(root):
        try:
            return os.path.relpath(path, root)
        except ValueError:           # different drive on Windows
            return path
    return os.path.basename(path)


def _print_details(reports: List[FlacReport], statuses: Sequence[str],
                   title: str, title_style: str, root: str = "",
                   limit: int = 40) -> None:
    rows = [r for r in reports if r.status in statuses]
    if not rows:
        return
    table = Table(title=title, header_style="bold cyan",
                  title_style=title_style, expand=True)
    # The path comes first and takes whatever is left: in an 80-column terminal
    # a row of fixed-width columns squeezes it to nothing, and a verdict you
    # cannot attach to a file is useless. What the cutoff implies is already
    # spelled out in the notes underneath, so it gets no column of its own.
    table.add_column("File", overflow="fold", ratio=1)
    table.add_column("Verdict", width=12)
    table.add_column("Format", width=16)
    table.add_column("Cuts at", width=8, justify="right")
    for report in rows[:limit]:
        table.add_row(
            _display_path(report.path, root),
            report.status,
            report.format_label,
            report.cutoff_label,
        )
    console.print(table)
    if len(rows) > limit:
        console.print(f"[dim]... and {len(rows) - limit} more (hidden).[/dim]")


def export_reports(reports: List[FlacReport], out_path: str) -> bool:
    """Writes every report to `out_path` as CSV."""
    return export_rows(
        out_path,
        ["status", "sample_rate", "bits", "channels", "cutoff_hz",
         "likely_source", "md5", "path", "notes"],
        (
            [
                r.status,
                r.stream.sample_rate if r.stream else "",
                r.stream.bits if r.stream else "",
                r.stream.channels if r.stream else "",
                r.cutoff_hz if r.cutoff_hz is not None else "",
                r.likely_source or "",
                "" if r.md5_ok is None else ("ok" if r.md5_ok else "mismatch"),
                r.path,
                " ".join(r.notes),
            ]
            for r in reports
        ),
    )


# ── Entry point ──────────────────────────────────────────────────────────────
def run_flac_check(
    path: str,
    recursive: bool = True,
    excludes: Optional[List[str]] = None,
    export_path: Optional[str] = None,
    spectrogram_dir: Optional[str] = None,
    check_md5: bool = True,
    seconds: int = _ANALYSIS_SECONDS,
    show_all: bool = False,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Verifies that FLAC files really hold lossless audio.

    Returns False when at least one file is a transcode, an upscale, corrupt
    or unreadable, so the exit code carries the verdict. Inconclusive files
    are not a failure: a recording with no treble simply cannot be judged this
    way, and guessing would be worse than saying so.
    """
    if not os.path.exists(path):
        print_error(f"The path '{path}' does not exist.")
        return False

    ffmpeg = ffmpeg_binary()
    if ffmpeg is None:
        print_warning(
            "ffmpeg was not found, so only the file headers can be read. "
            "Install it to analyse the audio itself."
        )

    if spectrogram_dir:
        try:
            os.makedirs(spectrogram_dir, exist_ok=True)
        except OSError as e:
            print_error(f"Could not create '{spectrogram_dir}': {e}")
            return False

    print_step(f"Analysing FLAC files in [bold]{path}[/bold]…")
    if ffmpeg and check_md5:
        console.print(
            "[dim]Checksum verification decodes every file in full; "
            "use --no-md5 for a faster spectral-only pass.[/dim]"
        )
    elif ffmpeg:
        console.print(
            "[dim]Checksums not verified (--no-md5): the spectrum is measured, "
            "corruption is not.[/dim]"
        )

    reports = scan(
        path, recursive=recursive, excludes=excludes, ffmpeg=ffmpeg,
        check_md5=check_md5, seconds=seconds, spectrogram_dir=spectrogram_dir,
        workers=workers, progress_callback=progress_callback,
    )
    if not reports:
        print_warning("No .flac files to check.")
        return True

    counts = _print_summary(reports)

    _print_details(
        reports, (TRANSCODED, UPSCALED, CORRUPT),
        "Not what they claim to be", "bold red", root=path,
    )
    _print_details(
        reports, (INCONCLUSIVE, UNREADABLE),
        "Could not be judged", "bold yellow", root=path, limit=20,
    )
    if show_all:
        _print_details(reports, (AUTHENTIC,), "Verified lossless", "bold green",
                       root=path)

    for report in reports:
        if report.status in FAILING or show_all:
            for note in report.notes:
                console.print(f"  [dim]{_display_path(report.path, path)}: {note}[/dim]")

    if export_path:
        export_reports(reports, export_path)

    failures = sum(counts[status] for status in FAILING)
    record_result(ToolResult(
        ok=failures == 0,
        data={
            "counts": dict(counts),
            "total": len(reports),
            "failures": failures,
        },
        files=[export_path] if export_path else [],
    ))
    if failures:
        print_error(
            f"{failures} file(s) are not genuine lossless copies. A cutoff is "
            "strong evidence, not a confession: check the spectrogram before "
            "deleting anything."
        )
        return False

    print_success(f"{counts[AUTHENTIC]} file(s) verified as genuine lossless audio.")
    if counts[INCONCLUSIVE]:
        console.print(
            f"[dim]{counts[INCONCLUSIVE]} file(s) had too little high-frequency "
            "content to judge (quiet, sparse or old recordings).[/dim]"
        )
    return True


def main() -> None:
    """CLI entry point for the FLAC Authenticity Checker."""
    parser = ArgumentParser(
        description="Check whether .flac files really hold lossless audio."
    )
    parser.add_argument("path", help="FLAC file or folder to check.")
    parser.add_argument("--no-recursive", action="store_true",
                        help="Do not recurse into subfolders.")
    parser.add_argument("-x", "--exclude", nargs="*", default=[],
                        help="Glob patterns to skip (e.g. 'demos/*').")
    parser.add_argument("--export", help="Write a CSV report to this path.")
    parser.add_argument("--spectrograms", metavar="DIR",
                        help="Render a spectrum PNG per file into this folder.")
    parser.add_argument("--no-md5", action="store_true",
                        help="Skip checksum verification (much faster).")
    parser.add_argument("--seconds", type=int_range(1), default=_ANALYSIS_SECONDS,
                        help="Seconds of audio to analyse per file.")
    parser.add_argument("--all", action="store_true",
                        help="Also list the files that passed.")
    parser.add_argument("--workers", type=int_range(1, 16), default=1,
                        help="Parallel worker threads (default: 1).")
    args = parser.parse_args()

    run_cli(lambda: run_flac_check(
        path=args.path,
        recursive=not args.no_recursive,
        excludes=args.exclude,
        export_path=args.export,
        spectrogram_dir=args.spectrograms,
        check_md5=not args.no_md5,
        seconds=args.seconds,
        show_all=args.all,
        workers=args.workers,
    ))


if __name__ == "__main__":
    main()
