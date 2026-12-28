"""Shared Textual CSS stylesheets for tool forms, execution view, and confirm modal."""
from __future__ import annotations

# ── Shared CSS ─────────────────────────────────────────────────────────────
_CSS = """
Screen {
    background: #080810;
}
Header {
    background: #0d0d1a;
    color: #22d3ee;
    text-style: bold;
}
Footer {
    background: #0d0d1a;
    color: #7c3aed;
}
ScrollableContainer.tool-body {
    background: #080810;
    scrollbar-color: #7c3aed #080810;
    scrollbar-color-active: #22d3ee #080810;
    scrollbar-corner-color: #080810;
    padding: 0 0 2 0;
}
.tool-panel {
    border: heavy #7c3aed;
    padding: 1 2;
    margin: 1 2 1 2;
    height: auto;
}
.section-sep {
    color: #7c3aed;
    text-style: bold;
    margin: 1 2 0 2;
    height: 1;
}
.field-label {
    color: #64748b;
    margin: 0 2 0 2;
    height: 1;
}
Input {
    border: tall #475569;
    background: #11111d;
    color: #e2e8f0;
    margin: 0 2 1 2;
}
Input:focus {
    border: tall #22d3ee;
    background: #1a1a2e;
}
Input.-invalid {
    border: tall #ef4444;
}
Select {
    margin: 0 2 1 2;
    height: auto;
}
Select SelectCurrent {
    border: tall #475569;
    background: #11111d;
    color: #e2e8f0;
}
Select:focus SelectCurrent {
    border: tall #22d3ee;
    background: #1a1a2e;
}
Select SelectOverlay {
    border: tall #22d3ee;
    background: #11111d;
    color: #e2e8f0;
}
RadioSet {
    background: #080810;
    border: tall #374151;
    margin: 0 2 1 2;
    height: auto;
    padding: 0 1;
}
RadioSet:focus {
    border: tall #22d3ee;
}
RadioButton {
    color: #64748b;
    background: #080810;
}
RadioButton.-selected {
    color: #22d3ee;
    text-style: bold;
}
Switch {
    margin: 0 2 1 2;
}
Switch > .switch--slider {
    color: #374151;
}
Switch.-on > .switch--slider {
    color: #22d3ee;
}
.sub-section {
    margin: 0;
    padding: 0;
    height: auto;
}
.error-msg {
    margin: 0 2 1 2;
    height: auto;
    min-height: 1;
}
.btn-row {
    margin: 1 2 0 2;
    height: auto;
}
#run-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    margin-right: 1;
    min-width: 18;
    text-style: bold;
}
#run-btn:hover {
    background: #22d3ee;
    color: #080810;
    text-style: bold;
    border: heavy #22d3ee;
}
#run-btn:focus {
    background: #a78bfa;
    border: heavy #22d3ee;
}
#back-btn {
    background: #0d0d1a;
    color: #7c3aed;
    border: heavy #374151;
    min-width: 12;
}
#back-btn:hover {
    background: #1a0a2e;
    border: heavy #7c3aed;
}
"""


# ── Execution screen CSS ───────────────────────────────────────────────────
_EXEC_CSS = _CSS + """
#exec-title {
    color: #22d3ee;
    text-style: bold;
    margin: 1 2 0 2;
    height: auto;
}
#exec-log {
    background: #050508;
    border: heavy #7c3aed;
    margin: 1 2 0 2;
    height: 1fr;
    scrollbar-color: #7c3aed #050508;
    scrollbar-color-active: #22d3ee #050508;
    color: #e2e8f0;
}
#exec-status {
    color: #a78bfa;
    margin: 0 2 0 2;
    height: 1;
    text-style: italic;
}
#exec-progress {
    margin: 0 2 0 2;
    height: 1;
}
#exec-cancel-btn {
    background: #7f1d1d;
    color: #ffffff;
    border: heavy #ef4444;
    min-width: 18;
    text-style: bold;
}
#exec-cancel-btn:hover {
    background: #ef4444;
    color: #080810;
    border: heavy #fca5a5;
}
#exec-cancel-btn:disabled {
    background: #0d0d1a;
    color: #374151;
    border: heavy #1f2937;
}
ExecutionScreen #back-btn:disabled {
    background: #0d0d1a;
    color: #374151;
    border: heavy #1f2937;
}
ExecutionScreen #back-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    text-style: bold;
}
ExecutionScreen #back-btn:hover {
    background: #22d3ee;
    color: #080810;
    border: heavy #22d3ee;
}
"""


# ── Confirm modal CSS ──────────────────────────────────────────────────────
_MODAL_CSS = """
ConfirmModal {
    align: center middle;
}
#confirm-dialog {
    background: #0d0d1a;
    border: heavy #7c3aed;
    padding: 1 2;
    width: 64;
    height: auto;
}
#confirm-msg {
    color: #e2e8f0;
    margin: 0 0 1 0;
    height: auto;
}
#confirm-row {
    height: auto;
    align: center middle;
    margin-top: 1;
}
ConfirmModal Button {
    margin: 0 1;
    min-width: 14;
}
#yes-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    text-style: bold;
}
#yes-btn:hover {
    background: #22d3ee;
    color: #080810;
    border: heavy #22d3ee;
}
#no-btn {
    background: #0d0d1a;
    color: #ef4444;
    border: heavy #374151;
    text-style: bold;
}
#no-btn:hover {
    background: #1a0000;
    border: heavy #ef4444;
}
"""

# ── Path picker modal CSS ──────────────────────────────────────────────────
_PICKER_CSS = """
PathPickerModal {
    align: center middle;
}
#picker-dialog {
    background: #0d0d1a;
    border: heavy #7c3aed;
    padding: 1 2;
    width: 82%;
    max-width: 96;
    height: 80%;
    max-height: 36;
}
#picker-title {
    color: #22d3ee;
    text-style: bold;
    margin: 0 0 1 0;
    height: 1;
}
#picker-current {
    color: #94a3b8;
    margin: 0 0 1 0;
    height: 1;
}
#picker-tree {
    background: #050508;
    border: tall #475569;
    color: #e2e8f0;
    height: 1fr;
    margin: 0 0 1 0;
}
#picker-tree:focus {
    border: tall #22d3ee;
}
#picker-row {
    height: auto;
    align: center middle;
}
PathPickerModal Button {
    margin: 0 1;
    min-width: 16;
}
#pick-select-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    text-style: bold;
}
#pick-select-btn:hover {
    background: #22d3ee;
    color: #080810;
    border: heavy #22d3ee;
}
#pick-up-btn {
    background: #0d0d1a;
    color: #22d3ee;
    border: heavy #374151;
}
#pick-cancel-btn {
    background: #0d0d1a;
    color: #ef4444;
    border: heavy #374151;
}
"""

# ── Preset manager modal CSS ───────────────────────────────────────────────
_PRESET_CSS = """
PresetModal {
    align: center middle;
}
#preset-dialog {
    background: #0d0d1a;
    border: heavy #7c3aed;
    padding: 1 2;
    width: 72;
    max-width: 90%;
    height: auto;
}
#preset-title {
    color: #22d3ee;
    text-style: bold;
    margin: 0 0 1 0;
    height: 1;
}
#preset-status {
    color: #94a3b8;
    margin: 0 0 1 0;
    height: auto;
}
#preset-row {
    height: auto;
    align: center middle;
    margin-top: 1;
}
PresetModal Button {
    margin: 0 1;
    min-width: 12;
}
#preset-load-btn, #preset-save-btn {
    background: #7c3aed;
    color: #ffffff;
    border: heavy #a78bfa;
    text-style: bold;
}
#preset-del-btn {
    background: #7f1d1d;
    color: #ffffff;
    border: heavy #ef4444;
}
#preset-cancel-btn {
    background: #0d0d1a;
    color: #94a3b8;
    border: heavy #374151;
}
"""

__all__ = ["_CSS", "_EXEC_CSS", "_MODAL_CSS", "_PICKER_CSS", "_PRESET_CSS"]
