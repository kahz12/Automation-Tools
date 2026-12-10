import os
from automation_tools.core import cancel
from automation_tools.core.cli import ArgumentParser, exit_code
import subprocess  # nosec B404 - only runs fixed external tools with argument lists, never a shell
import sys
from typing import Dict, List, Optional, Tuple
from urllib.parse import parse_qs, urlparse

from rich.markup import escape

from automation_tools.core.logger import console, print_error, print_step, print_success
from automation_tools.core.config import get_downloads_folder

# Wraps yt-dlp: single videos or whole playlists, video or audio-only, and it
# picks up interrupted downloads where they stopped.

def normalize_youtube_url(url: str) -> Optional[str]:
    """Validates and normalizes a video URL for yt-dlp.

    Allows any http/https domain supported by yt-dlp while blocking CLI option
    injection (leading '-') and non-web schemes (such as file://).
    """
    raw = (url or "").strip()
    if not raw or raw.startswith("-"):
        return None
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        parsed = urlparse(raw)
        host = (parsed.hostname or "").strip()
    except ValueError:
        # urlparse raises on malformed hosts such as "https://[x".
        return None
    if parsed.scheme.lower() not in ("http", "https"):
        return None
    if not host or "." not in host:
        return None
    return raw


def _query(url: str) -> Tuple[str, Dict[str, List[str]]]:
    """(host, query parameters) of `url`, empty when it cannot be parsed."""
    try:
        parsed = urlparse(url)
        return (parsed.hostname or "").lower(), parse_qs(parsed.query)
    except ValueError:
        return "", {}


def _in_a_playlist(url: str) -> bool:
    """True when the link carries a playlist id at all (list=...)."""
    return "list" in _query(url)[1]


def _is_playlist(url: str) -> bool:
    """True for a link to a playlist itself, not to a video playing inside one.

    `watch?v=ID&list=...` (and `youtu.be/ID?list=...`) is what the address bar
    and the share button give while a playlist or a Mix plays. Reading those
    as the playlist would turn "download this video" into dozens of downloads,
    and a Mix (list=RD...) never ends. They get the one video; --playlist, or the
    playlist switch in the menu, asks for the whole list.
    """
    host, query = _query(url)
    if "list" not in query:
        return False
    return "v" not in query and not host.endswith("youtu.be")


def _archive_name(mode: str) -> str:
    """Download-archive file for `mode`.

    yt-dlp records a video id once it is done, whatever was downloaded, so
    each mode needs its own file: with one shared archive the MP3 of a video
    fetched earlier would be skipped as "already downloaded" while the run
    still reported success. Video keeps the plain `.yt_archive.txt` name, so
    archives already on disk go on working.
    """
    return ".yt_archive.txt" if mode == "video" else f".yt_archive_{mode}.txt"


def _print_download_line(line: str) -> None:
    console.print(line, markup=False, highlight=False)


def run_youtube_downloader(
    url: str,
    mode: str = 'video',
    playlist: bool = False,
    resume: bool = True,
) -> bool:
    """Core download function:
    - Sets up the output directory (defaults to system Downloads).
    - Configures yt-dlp commands for video (MP4) or audio (MP3).
    - Handles playlist organization into subfolders.
    - Implements an archive file to skip previously downloaded content.
    """
    clean_url = normalize_youtube_url(url)
    if not clean_url:
        print_error(f"Invalid video URL: {escape(str(url))}")
        return False

    output_dir = get_downloads_folder()

    if not os.path.exists(output_dir):
        os.makedirs(output_dir)

    is_playlist = playlist or _is_playlist(clean_url)

    print_step(f"Preparing download in: [bold]{escape(output_dir)}[/bold]")
    if is_playlist:
        print_step("📚 Playlist mode activated.")
    elif _in_a_playlist(clean_url):
        console.print(
            "[dim]This link is a video playing inside a playlist: downloading only the "
            "video. Use --playlist (or the playlist switch in the menu) for the whole list.[/dim]"
        )

    # File naming template: 
    # For playlists, it creates a folder named after the playlist.
    if is_playlist:
        output_template = os.path.join(
            output_dir, '%(playlist_title)s', '%(playlist_index)03d - %(title)s.%(ext)s'
        )
    else:
        output_template = os.path.join(output_dir, '%(title)s.%(ext)s')

    # Construct the yt-dlp command.
    cmd = [sys.executable, '-m', 'yt_dlp']

    # Configuration for resuming and skipping duplicates.
    if resume:
        cmd.extend(['--continue', '--no-overwrites'])
        # Archive file ensures that re-running the same URL skips videos that are already finished.
        archive = os.path.join(output_dir, _archive_name(mode))
        cmd.extend(['--download-archive', archive])

    if is_playlist:
        cmd.append('--yes-playlist')
    else:
        cmd.append('--no-playlist')

    if mode == 'audio':
        print_step("Mode: Audio (MP3)")
        cmd.extend([
            '-x',                       # Extract audio.
            '--audio-format', 'mp3',    # Set format to MP3.
            '--audio-quality', '0',     # Set to best quality.
        ])
    else:
        print_step("Mode: Video (Max Resolution)")
        # Request best MP4 video or best overall if MP4 isn't available.
        cmd.extend([
            '-f', 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        ])

    if cancel.active():
        # Its output comes through the app here, one line each, and a progress
        # bar redrawing itself would be thousands of them.
        cmd.append('--no-progress')

    cmd.extend(['-o', output_template, '--', clean_url])

    console.print(f"[cyan]{'-' * 50}[/cyan]")
    try:
        # Run the command in a subprocess. A cancel kills it, and the partial
        # file it leaves is what --continue picks up next time.
        cancel.run(cmd, check=True, on_line=_print_download_line)
        console.print(f"[cyan]{'-' * 50}[/cyan]")
        print_success("Download completed successfully!")
        return True
    except subprocess.CalledProcessError as e:
        console.print(f"[cyan]{'-' * 50}[/cyan]")
        print_error(f"Error during download (code {e.returncode})")
        if resume:
            console.print("[dim]💡 If the download was interrupted, run it again: "
                          "it will automatically resume where it left off.[/dim]")
        return False
    except FileNotFoundError:
        console.print(f"[cyan]{'-' * 50}[/cyan]")
        print_error("'yt-dlp' not found. Please ensure it is installed (pip install yt-dlp).")
        return False


def main():
    """CLI entry point for the YouTube Downloader."""
    parser = ArgumentParser(description="YouTube Downloader (Video/Audio)")
    parser.add_argument("url", help="URL of the video or playlist")
    parser.add_argument("--mode", choices=['video', 'audio'], default='video', help="Download format")
    parser.add_argument("--playlist", action="store_true", help="Force playlist mode")
    parser.add_argument("--no-resume", action="store_true", help="Disable resume/archive skip")
    args = parser.parse_args()

    try:
        result = run_youtube_downloader(args.url, args.mode, playlist=args.playlist, resume=not args.no_resume)
    except KeyboardInterrupt:
        raise SystemExit(130)
    raise SystemExit(exit_code(result))


if __name__ == "__main__":
    main()
