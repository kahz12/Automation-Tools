from __future__ import annotations

import os
from typing import List, Optional

from automation_tools.ai import AIProviderError, Capability, get_provider
from automation_tools.ai.chunking import chunk_text
from automation_tools.core import cancel, fs, parallel
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.logger import console, print_error, print_step, print_warning
from automation_tools.core.registry import missing_extra_message
from automation_tools.core.result import ToolResult, record_result

try:
    import pypdf
    HAS_PYPDF = True
except ImportError:
    pypdf = None  # type: ignore[assignment]
    HAS_PYPDF = False

# Pulls text out of a PDF or TXT and asks the configured AI provider for an
# executive summary plus key bullets.

# Anything longer than this is split and summarised chunk by chunk.
CHUNK_CHARS = 28000


def extract_text_from_pdf(filepath: str) -> Optional[str]:
    """Extracts all text from a PDF file using pypdf."""
    if not HAS_PYPDF:
        print_error(missing_extra_message("pdf", "pypdf"))
        return None
    try:
        reader = pypdf.PdfReader(filepath)
        pages = []
        for page in reader.pages:
            cancel.check()
            pages.append(page.extract_text() or "")
        return "\n".join(pages)
    # Boundary for untrusted input: decoders raise many types on malformed files.
    except Exception as e:
        print_error(f"Error reading PDF: {e}")
        return None


def extract_text_from_txt(filepath: str) -> Optional[str]:
    """Reads text from a plain text file (UTF-8)."""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as e:
        print_error(f"Error reading text file: {e}")
        return None


def _chunk_text(text: str, max_chars: Optional[int] = None) -> List[str]:
    """Splits long text into smaller chunks to fit within AI model limits."""
    limit = CHUNK_CHARS if max_chars is None else max_chars
    return chunk_text(text, max_chars=limit, preserve_whitespace=False)


def _language_directive(lang: Optional[str]) -> str:
    if lang and lang.strip():
        return f"Respond in {lang.strip()}."
    return "Respond in the same language as the source document."


def _reduce_summaries(
    ai: object,
    partials: List[str],
    final_instruction: str,
    *,
    max_chars: Optional[int] = None,
) -> Optional[str]:
    """Recursively consolidates partial summaries if their combined text exceeds ``max_chars``."""
    limit = CHUNK_CHARS if max_chars is None else max_chars
    combined = "\n\n".join(partials)
    while len(combined) > limit:
        cancel.check()
        groups = _chunk_text(combined, max_chars=limit)
        if len(groups) <= 1:
            break
        next_level: List[str] = []
        for idx, group in enumerate(groups, 1):
            cancel.check()
            merged = ai.generate_text(  # type: ignore[attr-defined]
                f"Partial summaries (group {idx}/{len(groups)}):\n{group}",
                system=final_instruction,
            )
            if merged:
                next_level.append(merged)
        if not next_level:
            return None
        new_combined = "\n\n".join(next_level)
        if len(new_combined) >= len(combined):
            combined = new_combined
            break
        combined = new_combined

    cancel.check()
    return ai.generate_text(  # type: ignore[attr-defined]
        f"Partial summaries:\n{combined}",
        system=final_instruction,
    )


def run_summarizer(
    filepath: str,
    api_key: Optional[str] = None,
    out_path: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    lang: Optional[str] = None,
    base_url: Optional[str] = None,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Orchestrates the summarization workflow, recursive map-reduce style."""
    if not os.path.exists(filepath):
        print_error(f"File '{filepath}' does not exist.")
        return False

    ext = os.path.splitext(filepath)[1].lower()
    text = ""
    if ext == ".pdf":
        extracted = extract_text_from_pdf(filepath)
        text = extracted or ""
    elif ext in [".txt", ".md", ".py", ".json"]:
        extracted = extract_text_from_txt(filepath)
        text = extracted or ""
    else:
        print_error(f"Unsupported format: {ext}")
        return False

    if not text:
        print_error("Could not extract text from file.")
        return False

    provider_kwargs: dict[str, Optional[str]] = {
        "name": provider, "api_key": api_key, "model": model,
    }
    if base_url:
        provider_kwargs["base_url"] = base_url
    try:
        ai = get_provider(Capability.TEXT, **provider_kwargs)
    except AIProviderError as e:
        print_error(str(e))
        return False

    chunks = _chunk_text(text)
    lang_note = _language_directive(lang)

    chunk_instruction = (
        "You are an expert analyst. Read this fragment and extract:\n"
        "1. 3-5 concise key points.\n"
        "2. Any relevant numerical data, dates, or proper names.\n"
        "Preserve the structure of the original (titles/sections if they exist). "
        f"{lang_note} Use bullet list format."
    )
    final_instruction = (
        "You are an expert analyst. Synthesize the following partial summaries "
        "(each covering a part of the document in order) into:\n"
        "1. A 1-2 paragraph executive summary.\n"
        "2. A consolidated list of key bullet points.\n"
        f"Preserve titles/sections from the original if identifiable. {lang_note}"
    )

    if len(chunks) == 1:
        print_step("Generating summary with AI...")
        summary = ai.generate_text(
            f"Text:\n{chunks[0]}",
            system=(
                "You are an expert analyst. Please read the following text and generate:\n"
                "1. A 1-paragraph executive summary.\n"
                "2. A list of key points (bullet points).\n"
                f"Preserve main titles or sections if they exist. {lang_note}"
            ),
        )
    else:
        print_step(f"Long document: processing {len(chunks)} fragments (map-reduce).")
        indexed = list(enumerate(chunks, 1))

        def _summarize_one(pair: tuple[int, str]) -> Optional[str]:
            i, chunk = pair
            console.print(f"[dim]  • Fragment {i}/{len(chunks)}…[/dim]")
            part = ai.generate_text(
                f"Fragment {i}/{len(chunks)}:\n{chunk}",
                system=chunk_instruction,
            )
            if not part:
                print_warning(f"Could not summarize fragment {i}.")
                return None
            return f"### Fragment {i}\n{part}"

        mapped = parallel.map_concurrent(
            indexed,
            _summarize_one,
            workers=workers,
            progress_callback=progress_callback,
            label="Summarizing fragments",
        )
        partials = [p for p in mapped if p]
        if not partials:
            print_error("No partial summaries were generated.")
            return False

        print_step("Consolidating final summary…")
        summary = _reduce_summaries(ai, partials, final_instruction)

    if summary:
        console.print(f"\n[cyan]{'='*40}[/cyan]")
        console.print("[bold]GENERATED SUMMARY[/bold]")
        console.print(f"[cyan]{'='*40}[/cyan]\n")
        console.print(summary, markup=False)

        saved: List[str] = []
        if out_path:
            try:
                with fs.atomic_write(out_path, mode="w", encoding="utf-8") as f:
                    f.write(summary)
                saved.append(out_path)
                console.print(f"\n[dim]Summary saved to: {out_path}[/dim]")
            except OSError as e:
                print_error(f"Error saving file: {e}")
                return False

        record_result(ToolResult(
            ok=True,
            data={"chunks": len(chunks), "provider": getattr(ai, "name", provider or "unknown"), "lang": lang or "auto"},
            files=saved,
            text=summary,
        ))
        return True
    print_error("The AI returned no summary.")
    return False


def main() -> None:
    """CLI entry point for the Document Summarizer."""
    parser = ArgumentParser(description="Document Summarizer with AI")
    parser.add_argument("filepath", help="Path to the PDF, TXT, MD, PY or JSON file")
    parser.add_argument("--key", help="API key for the chosen provider (optional)")
    parser.add_argument("--out", help="Save summary to this file")
    parser.add_argument("--provider", help="AI provider (default: $AI_PROVIDER, or gemini)")
    parser.add_argument("--model", help="Override the provider's default model")
    parser.add_argument("--base-url", help="Custom OpenAI-compatible endpoint URL (or $AI_BASE_URL)")
    parser.add_argument("--workers", type=int_range(1, 16), default=1,
                        help="Parallel workers for multi-chunk summarization (default: 1)")
    parser.add_argument("--lang", help="Output language (default: match document language)")
    args = parser.parse_args()

    run_cli(lambda: run_summarizer(
        args.filepath,
        args.key,
        args.out,
        provider=args.provider,
        model=args.model,
        lang=args.lang,
        base_url=args.base_url,
        workers=args.workers,
    ))


if __name__ == "__main__":
    main()
