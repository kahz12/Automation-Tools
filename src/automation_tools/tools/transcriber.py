from __future__ import annotations

import os
from typing import Optional

from automation_tools.ai import AIProviderError, Capability, get_provider
from automation_tools.ai.chunking import strip_code_fence
from automation_tools.core import fs
from automation_tools.core.cli import ArgumentParser, run_cli
from automation_tools.core.logger import console, print_error, print_step
from automation_tools.core.result import ToolResult, record_result

# Transcribes audio or video files, in SRT or plain-text form, using an
# audio-capable AI provider. The upload/polling dance some providers need
# (e.g. Gemini's Files API) lives inside their adapter, not here.


def run_transcriber(
    filepath: str,
    mode: str = "srt",
    out_path: Optional[str] = None,
    api_key: Optional[str] = None,
    provider: Optional[str] = None,
    model: Optional[str] = None,
    base_url: Optional[str] = None,
) -> bool:
    """Transcribes an audio or video file, in SRT or plain-text form.

    Returns True only when a transcript was produced and written to disk.
    """
    if not os.path.exists(filepath):
        print_error(f"File '{filepath}' does not exist.")
        return False

    provider_kwargs: dict[str, Optional[str]] = {
        "name": provider, "api_key": api_key, "model": model,
    }
    if base_url:
        provider_kwargs["base_url"] = base_url
    try:
        ai = get_provider(Capability.AUDIO, **provider_kwargs)
    except AIProviderError as e:
        print_error(str(e))
        return False

    provider_name = getattr(ai, "name", provider or "unknown")
    print_step(f"Transcribing '{os.path.basename(filepath)}' with {provider_name}…")
    response_text = ai.transcribe(filepath, mode=mode)
    if not response_text:
        return False

    # Strip ```srt or bare ``` wrappers some models emit around transcripts.
    if mode == "srt":
        response_text = strip_code_fence(response_text, languages=("srt", "subrip"))

    console.print(f"\n[cyan]{'=' * 40}[/cyan]")
    console.print("[bold]TRANSCRIPTION[/bold]")
    console.print(f"[cyan]{'=' * 40}[/cyan]\n")
    console.print(response_text, markup=False)

    if not out_path:
        ext = ".srt" if mode == "srt" else ".txt"
        out_path = os.path.splitext(filepath)[0] + ext

    try:
        with fs.atomic_write(out_path, mode="w", encoding="utf-8") as f:
            f.write(response_text)
    except OSError as e:
        print_error(f"Error saving file: {e}")
        return False

    console.print(f"\n[dim]Transcription saved to: {out_path}[/dim]")
    record_result(ToolResult(
        ok=True,
        data={"mode": mode, "provider": provider_name},
        files=[out_path],
        text=response_text,
    ))
    return True


def main() -> None:
    """CLI entry point for the A/V Transcriber."""
    parser = ArgumentParser(description="Audio/Video Transcriber")
    parser.add_argument("filepath", help="Path to the audio or video file")
    parser.add_argument("--mode", choices=["srt", "txt"], default="srt",
                        help="Output format (srt or txt)")
    parser.add_argument("--out", help="Save output to this file")
    parser.add_argument("--key", help="API key for the chosen provider (optional)")
    parser.add_argument("--provider",
                        help="AI provider (default: $AI_PROVIDER, or gemini)")
    parser.add_argument("--model", help="Override the provider's default model")
    parser.add_argument("--base-url", help="Custom OpenAI-compatible endpoint URL (or $AI_BASE_URL)")
    args = parser.parse_args()

    run_cli(lambda: run_transcriber(
        args.filepath, args.mode, args.out, args.key,
        provider=args.provider, model=args.model, base_url=args.base_url,
    ))


if __name__ == "__main__":
    main()
