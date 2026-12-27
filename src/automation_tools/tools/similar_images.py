from dataclasses import dataclass
import os
from typing import Dict, List, Optional, Tuple

from rich.table import Table

from automation_tools.core import cancel, fs, parallel, prompt
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.fs import human_size
from automation_tools.core.logger import (
    console,
    print_error,
    print_step,
    print_success,
    print_warning,
)
from automation_tools.core.registry import missing_extra_message
from automation_tools.core.report import export_rows
from automation_tools.core.result import ToolResult, record_result

# Finds photos that look the same without being the same file.
#
# The Duplicate Detector hashes bytes, so it only ever catches exact copies.
# That misses what actually fills a phone: the same picture resized, sent
# through a chat app and re-compressed, saved as another format, or shot twice
# in a burst. Those are different files down to the last byte and identical to
# the eye.
#
# The trick is a perceptual hash (dHash): shrink the image to a 9x8 greyscale
# thumbnail and record, for each pixel, whether it is brighter than the one to
# its right. That throws away resolution, colour depth and compression noise
# and keeps the coarse structure, so two versions of one photo land on the same
# 64-bit value. Comparing two hashes is a XOR and a bit count.
#
# Only Pillow is needed, which the project already depends on: no numpy, no
# imagehash, no C extensions, so it runs the same on Termux as anywhere else.

try:
    from PIL import Image, ImageOps
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

SUPPORTED_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif")

DEFAULT_EXCLUDES = list(fs.DEFAULT_EXCLUDES) + [".thumbnails"]

# Hash side, in pixels. 8 gives the 64-bit hash the thresholds below assume.
HASH_SIZE = 8

# Hamming distance under which two images are called the same picture. 0 is
# pixel-structure identical; 10 starts pulling in merely similar compositions.
DEFAULT_THRESHOLD = 5
MAX_THRESHOLD = 64


@dataclass(slots=True)
class ImageInfo:
    """One scanned image and everything needed to rank it inside its group."""
    path: str
    hash: int
    size: int      # bytes on disk
    width: int
    height: int

    @property
    def pixels(self) -> int:
        """Width times height."""
        return self.width * self.height


# ── Hashing ──────────────────────────────────────────────────────────────────
def dhash(path: str, size: int = HASH_SIZE) -> Optional[Tuple[int, int, int]]:
    """Perceptual hash of an image, as (hash, width, height). None if unreadable.

    Uses ``draft("L", ...)`` before resizing so large JPEGs decode at reduced
    scale directly inside libjpeg, and ``exif_transpose`` so rotated portrait
    photos hash identically to transposed exports.
    """
    try:
        with Image.open(path) as img:
            width, height = img.size
            # Let JPEG decoders subsample directly to greyscale before full decode.
            if getattr(img, "format", None) == "JPEG":
                img.draft("L", (max(size * 4, 32), max(size * 4, 32)))
            oriented = ImageOps.exif_transpose(img)
            small = oriented.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
            pixels = small.tobytes()
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception:
        return None

    bits = 0
    stride = size + 1
    for row in range(size):
        base = row * stride
        for col in range(size):
            bits = (bits << 1) | int(pixels[base + col] > pixels[base + col + 1])
    return bits, width, height


def hamming(a: int, b: int) -> int:
    """Number of differing bits between two hashes."""
    return (a ^ b).bit_count()


# ── Scanning ─────────────────────────────────────────────────────────────────
def scan_images(
    directory: str,
    recursive: bool = True,
    excludes: Optional[List[str]] = None,
    *,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> Tuple[List[ImageInfo], int]:
    """Hashes every supported image under `directory`.

    Returns (images, unreadable_count). Symlinks are never followed.
    """
    patterns = list(DEFAULT_EXCLUDES) + list(excludes or [])
    paths = list(fs.walk_files(
        directory, recursive=recursive, excludes=patterns, extensions=SUPPORTED_EXTENSIONS,
    ))

    def _hash_one(full: str) -> Optional[ImageInfo]:
        cancel.check()
        result = dhash(full)
        if result is None:
            return None
        bits, width, height = result
        try:
            size = os.path.getsize(full)
        except OSError:
            return None
        return ImageInfo(full, bits, size, width, height)

    hashed = parallel.map_concurrent(
        paths,
        _hash_one,
        workers=workers,
        progress_callback=progress_callback,
        label="Hashing images",
    )
    images = [info for info in hashed if info is not None]
    unreadable = len(hashed) - len(images)
    return images, unreadable


def group_similar(images: List[ImageInfo], threshold: int = DEFAULT_THRESHOLD) -> List[List[ImageInfo]]:
    """Clusters images whose hashes are within `threshold` bits of each other.

    Similarity is not transitive, so this uses union-find: A near B and B near C
    puts all three in one group even when A and C are further apart. That is the
    behaviour you want for a burst of shots that drift frame by frame.

    Exactly equal hashes are merged first through a dictionary, so the pairwise
    pass only runs over distinct hashes. On a real photo folder, where most
    matches are re-saves of the same picture, that is the difference between a
    quick scan and a quadratic one.
    """
    parent = list(range(len(images)))

    def find(i: int) -> int:
        """Root of i's group, halving the path on the way (union-find)."""
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(a: int, b: int) -> None:
        """Merges the groups of a and b."""
        root_a, root_b = find(a), find(b)
        if root_a != root_b:
            parent[root_b] = root_a

    by_hash: Dict[int, List[int]] = {}
    for index, image in enumerate(images):
        by_hash.setdefault(image.hash, []).append(index)

    representatives = []
    for indexes in by_hash.values():
        for other in indexes[1:]:
            union(indexes[0], other)
        representatives.append(indexes[0])

    if threshold > 0 and representatives:
        # A BK-tree indexes metric values by their Hamming distance. Querying
        # only branches that can still contain a match avoids comparing every
        # distinct image with every other one, while still visiting every pair
        # within the requested threshold (and therefore preserving transitive
        # union-find clustering).
        tree: List[Tuple[int, int, Dict[int, int]]] = []

        def insert(value: int, representative: int) -> None:
            """Adds a hash and the image it represents to the BK-tree."""
            if not tree:
                tree.append((value, representative, {}))
                return
            node = 0
            while True:
                node_value, _node_rep, children = tree[node]
                distance = hamming(value, node_value)
                child = children.get(distance)
                if child is None:
                    children[distance] = len(tree)
                    tree.append((value, representative, {}))
                    return
                node = child

        def query(value: int) -> List[int]:
            """Images whose hash is within the threshold of value, found by walking the BK-tree."""
            matches: List[int] = []
            pending = [0]
            while pending:
                node = pending.pop()
                node_value, node_rep, children = tree[node]
                distance = hamming(value, node_value)
                if distance <= threshold:
                    matches.append(node_rep)
                low, high = distance - threshold, distance + threshold
                pending.extend(
                    child for edge_distance, child in children.items()
                    if low <= edge_distance <= high
                )
            return matches

        insert(images[representatives[0]].hash, representatives[0])
        for representative in representatives[1:]:
            cancel.check()
            value = images[representative].hash
            for match in query(value):
                union(representative, match)
            insert(value, representative)

    clusters: Dict[int, List[ImageInfo]] = {}
    for index in range(len(images)):
        clusters.setdefault(find(index), []).append(images[index])

    groups = [group for group in clusters.values() if len(group) > 1]
    for group in groups:
        group.sort(key=_rank, reverse=True)
    groups.sort(key=lambda g: sum(i.size for i in g[1:]), reverse=True)
    return groups


def _rank(image: ImageInfo) -> Tuple[int, int, str]:
    """Sort key that puts the version worth keeping first.

    Most pixels wins, then the larger file (less compression), then the path so
    two identical candidates always order the same way.
    """
    return image.pixels, image.size, image.path


def reclaimable_bytes(groups: List[List[ImageInfo]]) -> int:
    """Bytes freed by keeping only the best copy in every group."""
    return sum(image.size for group in groups for image in group[1:])


# ── Reporting ────────────────────────────────────────────────────────────────
def print_groups(groups: List[List[ImageInfo]], limit: int = 20) -> None:
    """Renders each group as a table, keeper first."""
    for number, group in enumerate(groups[:limit], 1):
        keeper = group[0]
        table = Table(
            title=f"Group {number} — {len(group)} versions of the same picture",
            header_style="bold cyan", title_style="bold magenta",
        )
        table.add_column("Keep", width=6)
        table.add_column("Resolution", justify="right")
        table.add_column("Size", justify="right", style="yellow")
        table.add_column("Diff", justify="right", style="dim")
        table.add_column("Path", overflow="fold")
        for image in group:
            is_keeper = image is keeper
            table.add_row(
                "[green]✓[/green]" if is_keeper else "[red]✗[/red]",
                f"{image.width}x{image.height}",
                human_size(image.size),
                "—" if is_keeper else str(hamming(keeper.hash, image.hash)),
                image.path,
            )
        console.print(table)
    if len(groups) > limit:
        console.print(f"[dim]... and {len(groups) - limit} more group(s) (hidden).[/dim]")


def _group_rows(groups: List[List[ImageInfo]]):
    for number, group in enumerate(groups, 1):
        keeper = group[0]
        for image in group:
            is_keeper = image is keeper
            yield [
                number,
                "keep" if is_keeper else "duplicate",
                image.width, image.height, image.size,
                0 if is_keeper else hamming(keeper.hash, image.hash),
                image.path,
            ]


def export_groups(groups: List[List[ImageInfo]], out_path: str) -> bool:
    """Writes the groups to `out_path` as CSV."""
    return export_rows(
        out_path,
        ["group", "role", "width", "height", "size_bytes", "distance", "path"],
        _group_rows(groups),
    )


# ── Entry point ──────────────────────────────────────────────────────────────
def run_similar_images(
    directory: str,
    threshold: int = DEFAULT_THRESHOLD,
    recursive: bool = True,
    excludes: Optional[List[str]] = None,
    export_path: Optional[str] = None,
    apply: bool = False,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Finds near-duplicate images and, with `apply`, deletes the extra copies.

    Nothing is removed unless `apply` is on and the confirmation is accepted;
    the best version of each group is always kept.

    Returns True when the scan completed, whether or not it found anything,
    unless a copy that was meant to be deleted could not be.
    """
    if not HAS_PILLOW:
        print_error(missing_extra_message("images", "Pillow"))
        return False
    if not os.path.isdir(directory):
        print_error(f"The directory '{directory}' does not exist.")
        return False
    if not 0 <= threshold <= MAX_THRESHOLD:
        print_error(f"Threshold must be between 0 and {MAX_THRESHOLD}.")
        return False

    print_step(f"Hashing images in [bold]{directory}[/bold] (threshold {threshold})…")
    images, unreadable = scan_images(
        directory, recursive=recursive, excludes=excludes,
        workers=workers, progress_callback=progress_callback,
    )
    if unreadable:
        print_warning(f"{unreadable} file(s) could not be read as images.")
    if not images:
        print_error(f"No images found ({', '.join(SUPPORTED_EXTENSIONS)}).")
        return False

    console.print(f"[dim]{len(images)} image(s) hashed.[/dim]")
    groups = group_similar(images, threshold=threshold)

    if not groups:
        print_success("No visually similar images found.")
        return True

    total = sum(len(group) for group in groups)
    console.print(
        f"\n[bold yellow]{len(groups)} group(s) covering {total} image(s).[/bold yellow]\n"
    )
    print_groups(groups)

    reclaimable = reclaimable_bytes(groups)
    console.print(
        f"\nRecoverable space: [bold green]{human_size(reclaimable)}[/bold green] "
        f"([dim]keeping the best copy of each group[/dim])\n"
    )

    if export_path:
        export_groups(groups, export_path)

    if not apply:
        print_warning("Simulation mode (dry-run). Nothing was deleted.")
        record_result(ToolResult(
            ok=True,
            data={"groups": len(groups), "reclaimable_bytes": reclaimable, "dry_run": True, "deleted": 0},
            files=[export_path] if export_path else [],
        ))
        return True

    doomed = [image for group in groups for image in group[1:]]
    confirm = prompt.confirm(
        f"Delete {len(doomed)} extra copy/copies ({human_size(reclaimable)})? "
        "The best version of each group is kept. This cannot be undone.",
        default=False,
    )
    if not confirm:
        print_warning("Cancelled. Nothing was deleted.")
        record_result(ToolResult(
            ok=True,
            data={"groups": len(groups), "reclaimable_bytes": reclaimable, "deleted": 0, "cancelled": True},
            warnings=["Confirmation declined; nothing was deleted. Pass --yes to approve non-interactively."],
        ))
        return True

    deleted = 0
    freed = 0
    for image in doomed:
        cancel.check()
        try:
            os.remove(image.path)
            deleted += 1
            freed += image.size
            console.print(f"[dim]Deleted:[/dim] {image.path}")
        except OSError as e:
            print_error(f"Could not delete {image.path}: {e}")

    print_success(f"Deleted {deleted}/{len(doomed)} file(s). Space freed: {human_size(freed)}")
    ok = deleted == len(doomed)
    record_result(ToolResult(
        ok=ok,
        data={"groups": len(groups), "deleted": deleted, "freed_bytes": freed},
        files=[export_path] if export_path else [],
    ))
    return ok


def main() -> None:
    """CLI entry point for the Similar Photo Finder."""
    parser = ArgumentParser(
        description="Find photos that look the same even when the files differ."
    )
    parser.add_argument("directory", help="Folder to scan.")
    parser.add_argument(
        "-t", "--threshold", type=int_range(0, MAX_THRESHOLD), default=DEFAULT_THRESHOLD,
        help=f"Bits of difference still counted as the same picture "
             f"(0 = strict, default: {DEFAULT_THRESHOLD}).",
    )
    parser.add_argument("--no-recursive", action="store_true", help="Do not recurse into subfolders.")
    parser.add_argument(
        "-x", "--exclude", nargs="*", default=[],
        help="Glob patterns to skip (e.g. '*_thumb.jpg').",
    )
    parser.add_argument("--export", help="Write a CSV report to this path.")
    parser.add_argument(
        "--apply", action="store_true",
        help="Delete the extra copies after confirming (defaults to dry-run).",
    )
    parser.add_argument(
        "-y", "--yes", action="store_true",
        help="Approve deletion confirmations without prompting.",
    )
    parser.add_argument(
        "--workers", type=int_range(1, 16), default=1,
        help="Parallel hashing workers (default: 1).",
    )
    args = parser.parse_args()

    def _run() -> bool:
        with prompt.auto_yes(args.yes):
            return run_similar_images(
                directory=args.directory,
                threshold=args.threshold,
                recursive=not args.no_recursive,
                excludes=args.exclude,
                export_path=args.export,
                apply=args.apply,
                workers=args.workers,
            )

    run_cli(_run)


if __name__ == "__main__":
    main()
