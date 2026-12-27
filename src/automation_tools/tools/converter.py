import os
import tempfile
from typing import Any, List, Optional, cast

from automation_tools.core import cancel, parallel
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.registry import missing_extra_message

try:
    from PIL import Image
    from PIL.Image import Image as PillowImage
    HAS_PILLOW = True
except ImportError:
    HAS_PILLOW = False

# Mapping of file extensions to Pillow image formats
FORMAT_MAP = {
    'jpg': 'JPEG',
    'jpeg': 'JPEG',
    'png': 'PNG',
    'webp': 'WEBP',
    'bmp': 'BMP',
    'tiff': 'TIFF',
    'gif': 'GIF',
}


def _next_output_path(input_path: str, output_format: str) -> str:
    """Return an output path that cannot overwrite an existing filesystem entry.

    Conversion is often run over a directory containing files with the same
    stem (for example ``photo.jpg`` and ``photo.png``).  Both would naturally
    map to ``photo.webp``; choose a numbered suffix for the later result.  A
    same-format conversion gets the existing ``_converted`` name first, then
    the same numbering policy.  ``lexists`` also protects dangling symlinks.
    """
    base_name = os.path.splitext(os.path.basename(input_path))[0]
    output_directory = os.path.dirname(input_path) if os.path.dirname(input_path) else '.'
    ext = output_format.lower()
    source = os.path.normcase(os.path.abspath(input_path))
    preferred = os.path.join(output_directory, f"{base_name}.{ext}")

    if os.path.normcase(os.path.abspath(preferred)) == source:
        stem = f"{base_name}_converted"
        candidate = os.path.join(output_directory, f"{stem}.{ext}")
        index = 1
        while os.path.lexists(candidate):
            candidate = os.path.join(output_directory, f"{stem}_{index}.{ext}")
            index += 1
        return candidate

    if not os.path.lexists(preferred):
        return preferred

    # The preferred name is occupied by another input or a prior result.
    # Number from the base (base_1, base_2, …), rather than nesting suffixes
    # (base_1_2), so repeated runs remain predictable.
    index = 1
    while True:
        candidate = os.path.join(output_directory, f"{base_name}_{index}.{ext}")
        if not os.path.lexists(candidate):
            return candidate
        index += 1


def convert_single_file(
    input_path: str,
    output_format: str,
    quality: int = 85,
) -> bool:
    """Converts one image file to `output_format`. False if it could not be read or written."""
    try:
        pillow_format = FORMAT_MAP.get(output_format.lower())
        if not pillow_format:
            print_error(f"Unsupported output format: {output_format}")
            return False

        if not HAS_PILLOW:
            print_error(missing_extra_message("images", "Pillow"))
            return False

        with Image.open(input_path) as img:
            image: PillowImage = img
            # JPEG does not support transparency; convert to RGB if necessary
            if pillow_format == 'JPEG' and image.mode in ('RGBA', 'P', 'LA'):
                image = image.convert('RGB')

            output_path = _next_output_path(input_path, output_format)

            save_kwargs: dict[str, Any] = {'format': pillow_format}
            if pillow_format in ('JPEG', 'WEBP'):
                save_kwargs['quality'] = max(1, min(100, quality))
                if pillow_format == 'JPEG':
                    save_kwargs['optimize'] = True

            image.save(output_path, **save_kwargs)

        console.print(f"Converted: '{input_path}' -> [green]'{output_path}'[/green]")
        return True
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception as e:
        print_error(f"Error converting '{input_path}': {e}")
        return False


def run_image_converter(
    input_path: str,
    output_format: str,
    quality: int = 85,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Converts an image, or every image in a directory, to `output_format`."""
    if not os.path.exists(input_path):
        print_error(f"The path '{input_path}' is not valid.")
        return False

    if output_format.lower() not in FORMAT_MAP:
        print_error(f"Unsupported output format: {output_format}")
        return False

    if os.path.isdir(input_path):
        print_step(f"Processing directory: {input_path}")
        supported_extensions = ('.png', '.jpg', '.jpeg', '.webp', '.bmp', '.tiff', '.gif')
        files = sorted(
            os.path.join(input_path, f)
            for f in os.listdir(input_path)
            if f.lower().endswith(supported_extensions)
            and os.path.isfile(os.path.join(input_path, f))
        )

        if not files:
            print_error("No supported images found in the directory.")
            return False

        outcomes = parallel.map_concurrent(
            files,
            lambda fp: convert_single_file(fp, output_format, quality=quality),
            workers=workers,
            progress_callback=progress_callback,
            label="Converting images",
        )
        success_count = sum(1 for ok in outcomes if ok)

        report = print_success if success_count == len(files) else print_warning
        report(f"Process completed. {success_count}/{len(files)} images converted.")
        return success_count == len(files)

    elif os.path.isfile(input_path):
        if convert_single_file(input_path, output_format, quality=quality):
            print_success("Image converted.")
            return True
        return False
    return False


def run_pdf_to_image(input_path: str, output_format: str = "png", dpi: int = 200) -> bool:
    """Renders each page of a PDF as an image. Needs `pdf2image` and the poppler binaries."""
    if not os.path.exists(input_path):
        print_error(f"The file '{input_path}' does not exist.")
        return False

    try:
        from pdf2image import convert_from_path
    except ImportError:
        print_error(
            "Missing 'pdf2image'. Install it with 'pip install pdf2image' and 'poppler' binary "
            "(Termux: 'pkg install poppler'; Debian/Ubuntu: 'apt install poppler-utils')."
        )
        return False

    fmt = output_format.lower()
    if FORMAT_MAP.get(fmt) is None:
        print_error(f"Unsupported format: {fmt}")
        return False

    try:
        print_step(f"Rendering PDF to {fmt.upper()} at {dpi} dpi…")
        base = os.path.splitext(input_path)[0]
        out_dir = base + "_pages"
        os.makedirs(out_dir, exist_ok=True)
        # Ask pdf2image for temporary paths instead of retaining every raster
        # page in memory.  A 300-page PDF can otherwise consume gigabytes.
        # ignore_cleanup_errors: after a cancel poppler may still be writing here,
        # and a failed cleanup must not replace the cancellation with an error.
        with tempfile.TemporaryDirectory(prefix="pdf-pages-", ignore_cleanup_errors=True) as staging:
            # paths_only=True makes pdf2image return file paths, although its
            # annotations always promise Image objects.
            page_paths = cast(List[str], cancel.interruptible(lambda: convert_from_path(
                input_path, dpi=dpi, output_folder=staging,
                paths_only=True, fmt=fmt,
            )))
            for i, page_path in enumerate(page_paths, 1):
                cancel.check()
                out = os.path.join(out_dir, f"page_{i:03d}.{fmt}")
                with Image.open(page_path) as page:
                    image: PillowImage = page
                    if fmt in {"jpg", "jpeg"} and image.mode != "RGB":
                        image = image.convert("RGB")
                    image.save(out, FORMAT_MAP[fmt])
                console.print(f"  → {out}")

        print_success(f"{len(page_paths)} page(s) exported to: {out_dir}")
        return True
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception as e:
        print_error(f"Error converting PDF: {e}")
        return False


def main() -> None:
    """Main entry point for the converter tool CLI."""
    parser = ArgumentParser(description="Converts an image or directory to a different format.")
    parser.add_argument("input_path", help="Path to the input file or directory.")
    parser.add_argument("output_format", help="Output format (png, jpg, webp, ...).")
    parser.add_argument("--quality", type=int_range(1, 100), default=85, help="JPEG/WebP quality (1-100, default 85).")
    parser.add_argument("--from-pdf", action="store_true", help="Render PDF to images (requires pdf2image).")
    parser.add_argument("--dpi", type=int_range(1), default=200, help="DPI when rendering PDF (default 200).")
    parser.add_argument("--workers", type=int_range(1, 16), default=1,
                        help="Parallel workers for batch conversion (default: 1).")
    args = parser.parse_args()

    def _run() -> bool:
        if args.from_pdf:
            return run_pdf_to_image(args.input_path, args.output_format, dpi=args.dpi)
        return run_image_converter(
            args.input_path, args.output_format, quality=args.quality, workers=args.workers,
        )

    run_cli(_run)


if __name__ == "__main__":
    main()
