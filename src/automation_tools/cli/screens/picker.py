"""Visual DirectoryTree modal for picking a file or directory in any TUI screen."""
from __future__ import annotations

from contextlib import suppress
import os
from pathlib import Path
from typing import Optional

from rich.text import Text
from textual import on
from textual.app import ComposeResult
from textual.binding import Binding
from textual.containers import Horizontal, Vertical
from textual.css.query import QueryError
from textual.screen import ModalScreen
from textual.widgets import Button, DirectoryTree, Static

from automation_tools.cli.screens.styles import _PICKER_CSS


def _resolve_start_dir(initial_path: str = "") -> str:
    """Resolves a sensible starting directory for ``PathPickerModal``."""
    raw = os.path.expanduser(initial_path.strip()) if initial_path else ""
    if raw:
        if os.path.isdir(raw):
            return os.path.abspath(raw)
        parent = os.path.dirname(os.path.abspath(raw))
        if os.path.isdir(parent):
            return parent
    return os.getcwd()


class PathPickerModal(ModalScreen[Optional[str]]):
    """Modal file/folder browser backed by Textual's ``DirectoryTree``."""

    CSS = _PICKER_CSS

    BINDINGS = [
        Binding("escape", "cancel", "Cancel"),
        Binding("ctrl+s", "select_current", "Select highlighted"),
        Binding("backspace", "go_up", "Parent folder", show=False),
    ]

    def __init__(self, initial_path: str = "", title: str = "Select file or folder") -> None:
        super().__init__()
        self._root = _resolve_start_dir(initial_path)
        self._selected = self._root
        self._title = title

    def compose(self) -> ComposeResult:
        """Directory tree, active path bar and Select / Up / Cancel controls."""
        with Vertical(id="picker-dialog"):
            yield Static(f"📂  {self._title}", id="picker-title")
            yield Static(Text(self._selected, style="#94a3b8"), id="picker-current")
            yield DirectoryTree(self._root, id="picker-tree")
            with Horizontal(id="picker-row"):
                yield Button("✓  Select", id="pick-select-btn")
                yield Button("↑  Parent", id="pick-up-btn")
                yield Button("✗  Cancel", id="pick-cancel-btn")

    def on_mount(self) -> None:
        """Focuses the directory tree immediately for keyboard navigation."""
        with suppress(QueryError):
            self.query_one("#picker-tree", DirectoryTree).focus()

    def _set_selected(self, path: str | Path) -> None:
        self._selected = str(path)
        with suppress(QueryError):
            self.query_one("#picker-current", Static).update(
                Text(self._selected, style="#94a3b8")
            )

    @on(DirectoryTree.FileSelected, "#picker-tree")
    def _file_selected(self, event: DirectoryTree.FileSelected) -> None:
        self.dismiss(str(event.path))

    @on(DirectoryTree.DirectorySelected, "#picker-tree")
    def _dir_selected(self, event: DirectoryTree.DirectorySelected) -> None:
        self._set_selected(event.path)

    def _highlighted_path(self) -> str:
        with suppress(QueryError):
            tree = self.query_one("#picker-tree", DirectoryTree)
            node = tree.cursor_node
            data = getattr(node, "data", None) if node is not None else None
            path = getattr(data, "path", None)
            if path is not None:
                return str(path)
        return self._selected

    @on(Button.Pressed, "#pick-select-btn")
    def _on_select(self) -> None:
        self.dismiss(self._highlighted_path())

    @on(Button.Pressed, "#pick-up-btn")
    def _on_up(self) -> None:
        self.action_go_up()

    @on(Button.Pressed, "#pick-cancel-btn")
    def _on_cancel(self) -> None:
        self.dismiss(None)

    def action_select_current(self) -> None:
        """Confirms the highlighted file or folder."""
        self.dismiss(self._highlighted_path())

    def action_go_up(self) -> None:
        """Navigates the tree root up to the parent directory."""
        parent = os.path.dirname(self._root)
        if not parent or parent == self._root or not os.path.isdir(parent):
            return
        self._root = parent
        self._set_selected(parent)
        with suppress(QueryError):
            tree = self.query_one("#picker-tree", DirectoryTree)
            tree.path = parent

    def action_cancel(self) -> None:
        """Closes the browser without changing the input."""
        self.dismiss(None)


__all__ = ["PathPickerModal"]
