"""Structured execution results shared between tools, JSON CLI mode, and pipelines.

A tool can return a ``ToolResult`` (or record one via ``record_result`` while
keeping its existing ``bool`` return type for backwards compatibility).
``ToolResult`` is truthy when ``ok`` is True and carries structured ``data``,
``files``, ``text`` and ``warnings`` that ``atools --json`` and future
pipelines consume without scraping formatted console prose.
"""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any, Iterator, List, Optional


@dataclass(slots=True)
class ToolResult:
    """Structured outcome of a tool run."""

    ok: bool = True
    exit_code: int = 0
    data: dict[str, Any] = field(default_factory=dict)
    files: List[str] = field(default_factory=list)
    text: Optional[str] = None
    warnings: List[str] = field(default_factory=list)
    error: Optional[str] = None

    def __post_init__(self) -> None:
        if not self.ok and self.exit_code == 0:
            self.exit_code = 1
        elif self.ok and self.exit_code != 0:
            self.ok = False

    def __bool__(self) -> bool:
        return self.ok

    def to_payload(self) -> dict[str, Any]:
        """Serialisable fields to merge into machine-readable output."""
        payload: dict[str, Any] = {}
        if self.data:
            payload["data"] = self.data
        if self.files:
            payload["files"] = list(self.files)
        if self.text is not None:
            payload["text"] = self.text
        if self.warnings:
            payload["warnings"] = list(self.warnings)
        if self.error:
            payload["error"] = self.error
        return payload


_result_sink: ContextVar[Optional[List[ToolResult]]] = ContextVar(
    "atools_result_sink", default=None
)


def record_result(result: ToolResult) -> ToolResult:
    """Publishes ``result`` to any enclosing ``capture_result()`` block."""
    sink = _result_sink.get()
    if sink is not None:
        sink.append(result)
    return result


@contextmanager
def capture_result() -> Iterator[List[ToolResult]]:
    """Captures ``ToolResult`` instances recorded while the block runs."""
    bucket: List[ToolResult] = []
    token = _result_sink.set(bucket)
    try:
        yield bucket
    finally:
        _result_sink.reset(token)


__all__ = ["ToolResult", "capture_result", "record_result"]
