import hashlib
import os
from typing import List, Optional

from automation_tools.ai import AIProviderError, Capability, get_provider
from automation_tools.core import cancel
from automation_tools.core.cli import ArgumentParser
from automation_tools.core.logger import console, print_error, print_step

# Translates text files, subtitles and code comments through the configured AI
# provider, keeping the original structure and formatting intact.

# Anything longer than this is split and translated chunk by chunk.
CHUNK_CHARS = 40000


def read_file(filepath: str) -> Optional[str]:
    """Reads the entire content of a text file (UTF-8)."""
    try:
        with open(filepath, 'r', encoding='utf-8') as f:
            return f.read()
    except (OSError, UnicodeDecodeError) as e:
        print_error(f"Error reading file: {e}")
        return None


def _chunk_text(text: str, max_chars: int = CHUNK_CHARS) -> List[str]:
    """Splits long text into manageable chunks.

    Prefers breaking at paragraph boundaries to maintain translation quality.
    The pieces concatenate back into the original exactly, whitespace included,
    so the caller can rebuild the file without inventing or losing line breaks.
    """
    if len(text) <= max_chars:
        return [text]

    chunks: List[str] = []
    remaining = text
    while len(remaining) > max_chars:
        # Search for a clean break point (double newline, newline, or period).
        cut = remaining.rfind("\n\n", 0, max_chars)
        if cut < max_chars // 2:
            cut = remaining.rfind("\n", 0, max_chars)
        if cut < max_chars // 2:
            cut = remaining.rfind(". ", 0, max_chars)
        if cut < max_chars // 2:
            cut = max_chars
        chunks.append(remaining[:cut])
        remaining = remaining[cut:]
    if remaining:
        chunks.append(remaining)
    return chunks


def _split_leading_newlines(chunk: str) -> "tuple[str, str]":
    """Splits a chunk into (leading newlines, body).

    The blank line between two paragraphs belongs to whichever chunk starts
    after the cut. Sending it to the model would just get it trimmed, so it is
    held back here and put in front of the translated body again.
    """
    body = chunk.lstrip("\n")
    return chunk[: len(chunk) - len(body)], body


def _chunk_cache_key(chunk: str, target_lang: str) -> str:
    """Generates a unique MD5 hash for a text chunk and its target language."""
    # Cache key only: MD5 is used for lookup, not for security.
    h = hashlib.md5(f"{target_lang}::{chunk}".encode("utf-8"), usedforsecurity=False).hexdigest()
    return h


def run_translator(filepath: str, target_lang: str, api_key: Optional[str] = None,
                   out_path: Optional[str] = None,
                   provider: Optional[str] = None,
                   model: Optional[str] = None) -> bool:
    """Core translation workflow:
    1. Validates file support and reads content.
    2. Chunks text if necessary.
    3. Translates each chunk using specialized system instructions to preserve formatting.
    4. Reassembles the translated parts.
    """
    if not os.path.exists(filepath):
        print_error(f"File '{filepath}' does not exist.")
        return False

    # List of common text-based formats that the tool can process safely.
    supported = ('.txt', '.md', '.srt', '.py', '.json', '.csv', '.xml', '.html', '.css', '.js')
    ext = os.path.splitext(filepath)[1].lower()

    if ext not in supported:
        print_error(f"Unsupported format: {ext}. \nSupported: {', '.join(supported)}")
        return False

    text = read_file(filepath)
    if not text:
        print_error("Could not read file content.")
        return False

    try:
        ai = get_provider(Capability.TEXT, name=provider, api_key=api_key, model=model)
    except AIProviderError as e:
        print_error(str(e))
        return False

    # System instruction tailored for precise, formatting-aware translation.
    instruction = f"""You are a professional translator. Translate the following text to the language: {target_lang}.

Strict Rules:
- Preserve exactly the original format: line breaks, indentation, spaces, and structure.
- If the text contains source code, translate ONLY the comments and strings, not the code logic.
- If the text is a subtitle file (.srt), translate ONLY the dialogue, not the timestamps or sequence numbers.
- If the text is JSON, translate ONLY the string values, not the keys.
- If the text is Markdown, preserve all Markdown syntax (headers, lists, links, code blocks, etc).
- If you receive a fragment that seems incomplete, assume it is part of a larger text and translate it without adding continuations.
- Do not add explanations, notes, or additional text. Return only the translated text."""

    chunks = _chunk_text(text)
    if len(chunks) > 1:
        print_step(f"Large file: split into {len(chunks)} fragments.")

    print_step(f"Translating to {target_lang} with AI...")

    # Simple in-memory cache to avoid redundant translations of identical chunks.
    cache: dict[str, str] = {}
    translated_parts: List[str] = []
    failed_chunks: List[int] = []

    for i, chunk in enumerate(chunks, 1):
        cancel.check()
        lead, body = _split_leading_newlines(chunk)
        key = _chunk_cache_key(body, target_lang)
        if key in cache:
            console.print(f"[dim]  • Fragment {i}/{len(chunks)}: reusing cached translation[/dim]")
            translated_parts.append(lead + cache[key])
            continue

        if len(chunks) > 1:
            console.print(f"[dim]  • Fragment {i}/{len(chunks)} ({len(chunk)} chars)…[/dim]")

        prompt = f"Text to translate:\n{body}"
        result = ai.generate_text(prompt, system=instruction)
        if not result:
            print_error(f"Could not translate fragment {i}/{len(chunks)}.")
            failed_chunks.append(i)
            continue
        cache[key] = result
        translated_parts.append(lead + result)

    if failed_chunks:
        print_error(
            f"Translation failed on fragment(s) {', '.join(map(str, failed_chunks))}; "
            "refusing to write a partially untranslated output."
        )
        return False

    # Straight concatenation: each part already carries the whitespace that
    # separated it from the one before. Joining on "\n" instead would collapse
    # every paragraph break the split had consumed.
    translation = "".join(translated_parts)

    # Preview the translation in the terminal.
    console.print(f"\n[cyan]{'=' * 40}[/cyan]")
    console.print("[bold]GENERATED TRANSLATION[/bold]")
    console.print(f"[cyan]{'=' * 40}[/cyan]\n")
    console.print(translation[:4000], markup=False)
    if len(translation) > 4000:
        console.print(f"[dim]... (preview truncated · total {len(translation)} characters)[/dim]")

    # Save output if a path was provided.
    saved: List[str] = []
    if out_path:
        from automation_tools.core import fs
        try:
            with fs.atomic_write(out_path, mode="w", encoding="utf-8") as f:
                f.write(translation)
            saved.append(out_path)
            console.print(f"\n[dim]Translation saved to: {out_path}[/dim]")
        except OSError as e:
            print_error(f"Error saving file: {e}")
            return False

    from automation_tools.core.result import ToolResult, record_result
    ok = bool(translation)
    record_result(ToolResult(
        ok=ok,
        data={"chunks": len(chunks), "target_lang": target_lang, "provider": getattr(ai, "name", provider or "unknown")},
        files=saved,
        text=translation,
    ))
    return ok


def main() -> None:
    """CLI entry point for the File Translator."""
    from automation_tools.core.cli import run_cli

    parser = ArgumentParser(description="File Translator with AI")
    parser.add_argument("filepath", help="Path to the file to translate")
    parser.add_argument("--lang", required=True, help="Target language")
    parser.add_argument("--key", help="API key for the chosen provider (optional)")
    parser.add_argument("--out", help="Save translation to this file")
    parser.add_argument("--provider", help="AI provider (default: $AI_PROVIDER, or gemini)")
    parser.add_argument("--model", help="Override the provider's default model")
    args = parser.parse_args()

    run_cli(lambda: run_translator(
        args.filepath, args.lang, args.key, args.out,
        provider=args.provider, model=args.model,
    ))


if __name__ == "__main__":
    main()
