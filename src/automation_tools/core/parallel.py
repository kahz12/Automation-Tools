"""Bounded thread-pool execution with cooperative cancellation and progress reporting.

Uses ``ThreadPoolExecutor`` (portable across Linux, macOS, Windows, and
Termux/Android without multiprocessing IPC/fork overhead) while copying each
caller's ``contextvars.Context`` into worker tasks so ``core.cancel``,
``core.logger``, and ``core.prompt`` behave identically across threads.
"""
from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
import contextvars
import os
from typing import Callable, List, Optional, Sequence, TypeVar

from automation_tools.core import cancel

T = TypeVar("T")
R = TypeVar("R")

ProgressFn = Callable[[Optional[float], Optional[float], Optional[str]], None]


def default_workers(cap: int = 8) -> int:
    """Sensible default worker count bounded for phones (Termux) and desktops."""
    cpus = os.cpu_count() or 2
    return max(1, min(cap, cpus))


def map_concurrent(
    items: Sequence[T],
    fn: Callable[[T], R],
    *,
    workers: int = 1,
    progress_callback: Optional[ProgressFn] = None,
    label: Optional[str] = None,
) -> List[R]:
    """Maps ``fn`` over ``items`` preserving order, cancellation, and progress.

    When ``workers <= 1`` or ``len(items) <= 1``, runs inline with zero thread
    overhead. Otherwise runs in a bounded ``ThreadPoolExecutor`` while polling
    ``cancel.check()`` so cancelling stops pending futures promptly.
    """
    total = len(items)
    if total == 0:
        return []

    def _report(done: int) -> None:
        if progress_callback is None:
            return
        msg = f"{label}: {done}/{total}" if label else f"{done}/{total}"
        progress_callback(float(done), float(total), msg)

    max_workers = max(1, min(workers, total))
    if max_workers == 1 or total == 1:
        results: List[R] = []
        for idx, item in enumerate(items, 1):
            cancel.check()
            results.append(fn(item))
            _report(idx)
        return results

    output: List[Optional[R]] = [None] * total
    completed = 0

    def _run_in_ctx(ctx: contextvars.Context, item: T) -> R:
        return ctx.run(fn, item)

    executor = ThreadPoolExecutor(max_workers=max_workers)
    future_to_index: dict[Future[R], int] = {}
    try:
        for idx, item in enumerate(items):
            cancel.check()
            ctx = contextvars.copy_context()
            fut = executor.submit(_run_in_ctx, ctx, item)
            future_to_index[fut] = idx

        pending = set(future_to_index.keys())
        while pending:
            cancel.check()
            done_set, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
            for fut in done_set:
                idx = future_to_index[fut]
                output[idx] = fut.result()
                completed += 1
                _report(completed)
    except BaseException:
        for fut in future_to_index:
            fut.cancel()
        executor.shutdown(wait=False, cancel_futures=True)
        raise
    else:
        executor.shutdown(wait=True)

    return [r for r in output]  # type: ignore[misc]


__all__ = ["ProgressFn", "default_workers", "map_concurrent"]
