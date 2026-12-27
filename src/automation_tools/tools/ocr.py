from __future__ import annotations

import io
import os
import threading
from typing import List, Optional, Tuple

from automation_tools.ai import AIProviderError, Capability, get_provider
from automation_tools.ai.chunking import strip_code_fence
from automation_tools.core import cancel, fs, parallel
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.logger import (
    console,
    print_error,
    print_step,
    print_success,
    print_warning,
)
from automation_tools.core.result import ToolResult, record_result

# Extract text from images or scanned documents using a vision-capable AI
# provider. Works on a single image or a whole folder (batch), and can output
# either a faithful plain-text transcription or reconstructed Markdown.

DIRECT_MIME = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}
CONVERTIBLE_EXTS = {".bmp", ".gif", ".tif", ".tiff"}
IMAGE_EXTS = set(DIRECT_MIME) | CONVERTIBLE_EXTS

# Automatic resize limits so multi-megapixel scans stay well below provider
# base64 payload caps (e.g. Anthropic's 5 MB inline limit).
MAX_IMAGE_SIDE = 2048
MAX_IMAGE_BYTES = 3_500_000


def _image_to_bytes(path: str) -> Tuple[bytes, str]:
    """Loads an image as (data, mime_type), downscaling oversized scans cleanly."""
    ext = os.path.splitext(path)[1].lower()
    raw_size = os.path.getsize(path)
    if ext in DIRECT_MIME and raw_size <= MAX_IMAGE_BYTES:
        # Check pixel dimensions when Pillow is available; small direct files pass straight through.
        try:
            from PIL import Image, ImageOps
            with Image.open(path) as img:
                if max(img.size) <= MAX_IMAGE_SIDE:
                    with open(path, "rb") as f:
                        return f.read(), DIRECT_MIME[ext]
                resized = ImageOps.exif_transpose(img).convert("RGB")
                resized.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
                buf = io.BytesIO()
                resized.save(buf, format="JPEG", quality=88, optimize=True)
                return buf.getvalue(), "image/jpeg"
        except ImportError:
            with open(path, "rb") as f:
                return f.read(), DIRECT_MIME[ext]

    from PIL import Image, ImageOps

    with Image.open(path) as img:
        prepared = ImageOps.exif_transpose(img).convert("RGB")
        if max(prepared.size) > MAX_IMAGE_SIDE:
            prepared.thumbnail((MAX_IMAGE_SIDE, MAX_IMAGE_SIDE), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        if ext in DIRECT_MIME and raw_size > MAX_IMAGE_BYTES:
            prepared.save(buf, format="JPEG", quality=85, optimize=True)
            return buf.getvalue(), "image/jpeg"
        prepared.save(buf, format="PNG")
        return buf.getvalue(), "image/png"


def _collect_images(path: str, recursive: bool = False) -> List[str]:
    """Returns the image files to process for a file or directory `path`."""
    return list(fs.walk_files(path, recursive=recursive,
                              extensions=tuple(sorted(IMAGE_EXTS))))


def _build_prompt(markdown: bool = False, language: Optional[str] = None) -> str:
    """Builds the OCR instruction sent alongside the image."""
    parts = [
        "You are a precise OCR engine. Transcribe ALL text visible in the image "
        "exactly as it appears, preserving line breaks, paragraphs, and reading "
        "order. Do not translate, summarize, correct spelling, or add any "
        "commentary. If a region is unreadable, write [illegible] in its place.",
    ]
    if markdown:
        parts.append(
            "Format the result as clean Markdown, reconstructing headings, lists, "
            "and tables where the layout implies them."
        )
    if language:
        parts.append(f"The text is primarily written in {language}.")
    parts.append("Output only the transcribed text, nothing else.")
    return " ".join(parts)


def ocr_image(
    provider,
    path: str,
    markdown: bool = False,
    language: Optional[str] = None,
) -> Optional[str]:
    """Runs OCR on a single image and returns the transcribed text (or None)."""
    try:
        image_bytes, mime_type = _image_to_bytes(path)
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception as e:
        print_error(f"Could not read image '{os.path.basename(path)}': {e}")
        return None

    prompt_text = _build_prompt(markdown=markdown, language=language)
    text = provider.generate_vision(prompt_text, image_bytes, mime_type)
    if text and markdown:
        text = strip_code_fence(text, languages=("markdown", "md"))
    return text


def _output_path(src: str, out_dir: Optional[str], ext: str) -> str:
    """Computes a non-destructive .txt/.md output path for a source image."""
    base = os.path.splitext(os.path.basename(src))[0] + ext
    target_dir = out_dir if out_dir else os.path.dirname(src) or "."
    resolved = fs.unique_path(os.path.join(target_dir, base), policy="rename")
    assert resolved is not None
    return resolved


def _write_text(text: str, out_path: str) -> bool:
    """Writes transcribed text atomically to disk, returning success."""
    try:
        with fs.atomic_write(out_path, mode="w", encoding="utf-8", create_parents=True) as f:
            f.write(text)
        return True
    except OSError as e:
        print_error(f"Could not write '{out_path}': {e}")
        return False


def run_ocr(
    path: str,
    api_key: Optional[str] = None,
    out_path: Optional[str] = None,
    markdown: bool = False,
    language: Optional[str] = None,
    recursive: bool = False,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Core workflow: OCR a single image or every image in a folder."""
    if not os.path.exists(path):
        print_error(f"The path '{path}' does not exist.")
        return False

    images = _collect_images(path, recursive=recursive)
    if not images:
        print_error(f"No supported images found ({', '.join(sorted(IMAGE_EXTS))}).")
        return False

    provider_kwargs: dict[str, Optional[str]] = {
        "name": provider, "api_key": api_key, "model": model,
    }
    if base_url:
        provider_kwargs["base_url"] = base_url
    try:
        ai = get_provider(Capability.VISION, **provider_kwargs)
    except AIProviderError as e:
        print_error(str(e))
        return False

    ext = ".md" if markdown else ".txt"
    provider_name = getattr(ai, "name", provider or "unknown")

    if os.path.isfile(path):
        print_step(f"Reading text from '{os.path.basename(path)}' with {provider_name}…")
        text = ocr_image(ai, path, markdown=markdown, language=language)
        if not text:
            print_error("No text could be extracted.")
            return False
        console.print(f"\n[cyan]{'=' * 40}[/cyan]")
        console.print("[bold]EXTRACTED TEXT[/bold]")
        console.print(f"[cyan]{'=' * 40}[/cyan]\n")
        console.print(text, markup=False)
        saved: List[str] = []
        if out_path and _write_text(text, out_path):
            saved.append(out_path)
            print_success(f"Text saved to: {out_path}")
        record_result(ToolResult(
            ok=True,
            data={"processed": 1, "provider": provider_name, "markdown": markdown},
            files=saved,
            text=text,
        ))
        return True

    print_step(f"Running OCR on {len(images)} image(s)…")

    write_lock = threading.Lock()

    def _process_one(img_path: str) -> Optional[str]:
        cancel.check()
        console.print(f"[dim]  • {os.path.basename(img_path)}…[/dim]")
        text = ocr_image(ai, img_path, markdown=markdown, language=language)
        if not text:
            print_warning(f"No text extracted from {os.path.basename(img_path)}.")
            return None
        # Persist each completed transcription immediately so cancelling mid-batch
        # keeps all work already paid for.
        with write_lock:
            target = _output_path(img_path, out_path, ext)
            ok_write = _write_text(text, target)
        if ok_write:
            console.print(f"  ✓ {os.path.basename(img_path)} → '{os.path.basename(target)}'")
            return target
        return None

    outcomes = parallel.map_concurrent(
        images,
        _process_one,
        workers=workers,
        progress_callback=progress_callback,
        label="OCR images",
    )

    written_files = [target for target in outcomes if target is not None]
    done = len(written_files)

    if done:
        print_success(f"Transcribed {done}/{len(images)} image(s).")
    else:
        print_error("No images could be transcribed.")

    ok = done > 0
    record_result(ToolResult(
        ok=ok,
        data={"processed": done, "total": len(images), "provider": provider_name},
        files=written_files,
    ))
    return ok


def main() -> None:
    """CLI entry point for the AI OCR tool."""
    parser = ArgumentParser(
        description="AI OCR: extract text from images or scans using a vision-capable AI provider."
    )
    parser.add_argument("path", help="Image file or a folder of images.")
    parser.add_argument("--key", help="API key for the chosen provider (optional)")
    parser.add_argument("--out", help="Output file (single image) or output folder (batch).")
    parser.add_argument("--markdown", action="store_true",
                        help="Reconstruct layout as Markdown instead of plain text.")
    parser.add_argument("--language", help="Hint for the primary language of the text.")
    parser.add_argument("--recursive", action="store_true",
                        help="Recurse into subfolders when a folder is given.")
    parser.add_argument("--provider",
                        help="AI provider (default: $AI_PROVIDER, or gemini)")
    parser.add_argument("--model", help="Override the provider's default model")
    parser.add_argument("--base-url", help="Custom OpenAI-compatible endpoint URL (or $AI_BASE_URL)")
    parser.add_argument("--workers", type=int_range(1, 16), default=1,
                        help="Parallel workers for batch OCR (default: 1)")
    args = parser.parse_args()

    run_cli(lambda: run_ocr(
        path=args.path,
        api_key=args.key,
        out_path=args.out,
        markdown=args.markdown,
        language=args.language,
        recursive=args.recursive,
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        workers=args.workers,
    ))


if __name__ == "__main__":
    main()
