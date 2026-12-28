from __future__ import annotations

import hashlib
import os
from typing import Dict, List, Optional, Tuple

from automation_tools.ai import AIProviderError, Capability, get_provider
from automation_tools.ai.chunking import chunk_text
from automation_tools.core import cancel, fs, parallel
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.logger import console, print_error, print_step
from automation_tools.core.result import ToolResult, record_result

# Translates text files, subtitles and code comments through the configured AI
# provider, keeping the original structure and formatting intact.

# Sized conservatively (~3k–4k tokens) so translated output fits comfortably
# inside standard 4096/8192 max_tokens limits without silent truncation.
CHUNK_CHARS = 12000


def read_file(filepath: str) -> Optional[str]:
    """Reads the entire content of a text file (UTF-8)."""
    try:
        with open(filepath, encoding="utf-8") as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as e:
        print_error(f"Error reading file: {e}")
        return None


def _chunk_text(text: str, max_chars: Optional[int] = None, *, ext: str = "") -> List[str]:
    """Splits large files into format-aware chunks while preserving whitespace."""
    limit = CHUNK_CHARS if max_chars is None else max_chars
    return chunk_text(text, max_chars=limit, ext=ext, preserve_whitespace=True)


def _split_leading_newlines(chunk: str) -> Tuple[str, str]:
    """Separates the newline glue at the start of a chunk from its content.

    The glue is kept out of the prompt and put back afterwards, because models
    tend to trim leading blank lines from their output.
    """
    body = chunk.lstrip("\n")
    return chunk[:len(chunk) - len(body)], body


def _chunk_cache_key(chunk: str, target_lang: str) -> str:
    """MD5 cache key for deduplicating identical chunks during translation."""
    h = hashlib.md5(usedforsecurity=False)
    h.update(target_lang.lower().encode("utf-8"))
    h.update(b"::")
    h.update(chunk.encode("utf-8"))
    return h.hexdigest()


def run_translator(
    filepath: str,
    target_lang: str,
    api_key: Optional[str] = None,
    out_path: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
    workers: int = 1,
    progress_callback: Optional[parallel.ProgressFn] = None,
) -> bool:
    """Translates ``filepath`` into ``target_lang``, preserving structure."""
    if not os.path.exists(filepath):
        print_error(f"File '{filepath}' does not exist.")
        return False

    ext = os.path.splitext(filepath)[1].lower()
    supported = [".txt", ".md", ".srt", ".py", ".js", ".html", ".json", ".csv", ".xml"]
    if ext not in supported:
        print_error(f"Unsupported format: {ext}. Supported: {', '.join(supported)}")
        return False

    text = read_file(filepath)
    if not text:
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

    instruction = f"""You are an expert professional translator. Translate the following text into {target_lang}.

Strict rules:
- Preserve the EXACT original formatting (indentation, line breaks, tags, symbols).
- If the text contains source code, translate ONLY the comments and strings, not the code logic.
- If the text is a subtitle file (.srt), translate ONLY the dialogue, not the timestamps or sequence numbers.
- If the text is JSON, translate ONLY the string values, not the keys.
- If the text is Markdown, preserve all Markdown syntax (headers, lists, links, code blocks, etc).
- If you receive a fragment that seems incomplete, assume it is part of a larger text and translate it without adding continuations.
- Do not add explanations, notes, or additional text. Return only the translated text."""

    chunks = _chunk_text(text, ext=ext)
    if len(chunks) > 1:
        print_step(f"Large file: split into {len(chunks)} fragments.")

    print_step(f"Translating to {target_lang} with AI...")

    # Deduplicate unique bodies so identical chunks are translated once even in parallel.
    split_chunks = [_split_leading_newlines(c) for c in chunks]
    unique_order: List[Tuple[str, str]] = []
    seen_keys: set[str] = set()
    chunk_keys: List[str] = []
    for _lead, body in split_chunks:
        key = _chunk_cache_key(body, target_lang)
        chunk_keys.append(key)
        if key not in seen_keys:
            seen_keys.add(key)
            unique_order.append((key, body))

    total_unique = len(unique_order)

    def _translate_unique(entry: Tuple[int, str, str]) -> Tuple[str, Optional[str]]:
        idx, key, body = entry
        cancel.check()
        if len(chunks) > 1:
            console.print(f"[dim]  • Fragment {idx}/{total_unique} ({len(body)} chars)…[/dim]")
        result = ai.generate_text(f"Text to translate:\n{body}", system=instruction)
        if not result:
            print_error(f"Could not translate fragment {idx}/{total_unique}.")
        return key, result

    work = [(idx, key, body) for idx, (key, body) in enumerate(unique_order, 1)]
    pairs = parallel.map_concurrent(
        work,
        _translate_unique,
        workers=workers,
        progress_callback=progress_callback,
        label="Translating fragments",
    )

    cache: Dict[str, str] = {}
    failed_chunks: List[int] = []
    for idx, (key, res) in enumerate(pairs, 1):
        if res is None:
            failed_chunks.append(idx)
        else:
            cache[key] = res

    if failed_chunks:
        print_error(
            f"Translation failed on fragment(s) {', '.join(map(str, failed_chunks))}; "
            "refusing to write a partially untranslated output."
        )
        return False

    translated_parts = [
        lead + cache[key]
        for (lead, _body), key in zip(split_chunks, chunk_keys, strict=True)
    ]
    translation = "".join(translated_parts)

    console.print(f"\n[cyan]{'=' * 40}[/cyan]")
    console.print("[bold]GENERATED TRANSLATION[/bold]")
    console.print(f"[cyan]{'=' * 40}[/cyan]\n")
    console.print(translation[:4000], markup=False)
    if len(translation) > 4000:
        console.print(f"[dim]... (preview truncated · total {len(translation)} characters)[/dim]")

    saved: List[str] = []
    if out_path:
        try:
            with fs.atomic_write(out_path, mode="w", encoding="utf-8") as f:
                f.write(translation)
            saved.append(out_path)
            console.print(f"\n[dim]Translation saved to: {out_path}[/dim]")
        except OSError as e:
            print_error(f"Error saving file: {e}")
            return False

    ok = bool(translation)
    record_result(ToolResult(
        ok=ok,
        data={
            "chunks": len(chunks),
            "target_lang": target_lang,
            "provider": getattr(ai, "name", provider or "unknown"),
        },
        files=saved,
        text=translation,
    ))
    return ok


def main() -> None:
    """CLI entry point for the File Translator."""
    parser = ArgumentParser(description="File Translator with AI")
    parser.add_argument("filepath", help="Path to the file to translate")
    parser.add_argument("--lang", required=True, help="Target language")
    parser.add_argument("--key", help="API key for the chosen provider (optional)")
    parser.add_argument("--out", help="Save translation to this file")
    parser.add_argument("--provider", help="AI provider (default: $AI_PROVIDER, or gemini)")
    parser.add_argument("--model", help="Override the provider's default model")
    parser.add_argument("--base-url", help="Custom OpenAI-compatible endpoint URL (or $AI_BASE_URL)")
    parser.add_argument("--workers", type=int_range(1, 16), default=1,
                        help="Parallel workers for multi-chunk translation (default: 1)")
    args = parser.parse_args()

    run_cli(lambda: run_translator(
        args.filepath,
        args.lang,
        args.key,
        args.out,
        provider=args.provider,
        model=args.model,
        base_url=args.base_url,
        workers=args.workers,
    ))


if __name__ == "__main__":
    main()
