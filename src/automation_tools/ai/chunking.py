"""Shared text chunking, Markdown fence unwrapping, and secret redaction for AI tools."""
from __future__ import annotations

import re
from typing import List, Tuple

_FENCE_RE = re.compile(r"^```[A-Za-z0-9_+-]*\s*\n(.*?)\n```\s*$", re.DOTALL)

_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?-----END [A-Z0-9 ]*PRIVATE KEY-----",
    re.DOTALL,
)
_KNOWN_TOKEN_RE = re.compile(
    r"\b("
    r"sk-(?:proj-|ant-)?[A-Za-z0-9_-]{16,}"
    r"|AIza[0-9A-Za-z_-]{20,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|gsk_[A-Za-z0-9]{20,}"
    r"|xai-[A-Za-z0-9]{20,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r")\b"
)
_SECRET_ASSIGN_RE = re.compile(
    r"((?:API_?KEY|AUTH_?TOKEN|ACCESS_?TOKEN|SECRET_?KEY|CLIENT_?SECRET|PASSWORD|PRIVATE_?KEY)"
    r"\s*[:=]\s*['\"]?)([^\s'\"#,;]{8,})(['\"]?)",
    re.IGNORECASE,
)


def strip_code_fence(text: str, *, languages: Tuple[str, ...] = ()) -> str:
    """Removes a single outer Markdown code fence wrapping the entire response."""
    stripped = text.strip()
    if not stripped.startswith("```") or not stripped.endswith("```"):
        return text
    match = _FENCE_RE.match(stripped)
    if not match:
        return text
    if languages:
        first_line = stripped.splitlines()[0].strip()[3:].strip().lower()
        if first_line and first_line not in {lang.lower() for lang in languages}:
            return text
    return match.group(1).strip()


def _chunk_srt(text: str, max_chars: int) -> List[str]:
    """Splits SRT subtitles only between complete cues (preserving blank lines)."""
    blocks = re.split(r"(\r?\n\r?\n)", text)
    chunks: List[str] = []
    current: List[str] = []
    current_len = 0
    for part in blocks:
        if current and current_len + len(part) > max_chars and part.strip():
            chunks.append("".join(current))
            current = [part]
            current_len = len(part)
        else:
            current.append(part)
            current_len += len(part)
    if current:
        chunks.append("".join(current))
    return chunks


def chunk_text(
    text: str,
    max_chars: int = 12000,
    *,
    ext: str = "",
    preserve_whitespace: bool = False,
) -> List[str]:
    """Splits long text cleanly at format-appropriate boundaries.

    - ``.srt``: splits only between subtitle cues so timestamps and dialogue stay intact.
    - Other text/code/Markdown: prefers double-newline paragraph breaks, then
      single newlines, then sentence boundaries.
    """
    if len(text) <= max_chars:
        return [text]
    if ext.lower() == ".srt":
        return _chunk_srt(text, max_chars)

    chunks: List[str] = []
    remaining = text
    while len(remaining) > max_chars:
        cut = remaining.rfind("\n\n", 0, max_chars)
        if cut < max_chars // 2:
            cut = remaining.rfind("\n", 0, max_chars)
        if cut < max_chars // 2:
            cut = remaining.rfind(". ", 0, max_chars)
        if cut < max_chars // 2:
            cut = max_chars
        chunks.append(remaining[:cut])
        remaining = remaining[cut:] if preserve_whitespace else remaining[cut:].lstrip("\n")
    if remaining:
        chunks.append(remaining)
    return chunks


def redact_secrets(text: str) -> str:
    """Masks private keys, cloud tokens, and inline secret assignments before LLM upload."""
    redacted = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    redacted = _KNOWN_TOKEN_RE.sub("[REDACTED_TOKEN]", redacted)
    redacted = _SECRET_ASSIGN_RE.sub(r"\1[REDACTED]\3", redacted)
    return redacted


__all__ = ["chunk_text", "redact_secrets", "strip_code_fence"]
