"""Tests for shared JSON/TOML presets (CLI + TUI), multi-step pipelines, and debounced directory watching."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess  # nosec B404 - runs bash -n syntax check on generated script
import threading
from types import SimpleNamespace

import pytest
from textual.app import App
from textual.widgets import Button, Input, Switch

from automation_tools.cli import completions, dispatch
from automation_tools.cli.screens import PresetModal, RenamerScreen, VaultScreen
from automation_tools.core import cancel, pipeline, presets, watch
from automation_tools.tools import summarizer, translator, web_clipper


class _ScreenHarness(App):
    def __init__(self, screen):
        super().__init__()
        self._first = screen

    def on_mount(self) -> None:
        self.push_screen(self._first)


# ── Shared Presets (JSON & TOML, CLI & TUI) ──────────────────────────────────
@pytest.mark.parametrize("ext", [".json", ".toml"])
def test_presets_roundtrip_json_and_toml(tmp_path, ext):
    store_file = str(tmp_path / f"presets{ext}")
    p = presets.Preset(
        name="photos-1600",
        tool="image_processor",
        args=["--op", "resize", "--max-size", "1600", "--workers", "4"],
        fields={"max-size": "1600", "recursive": True},
        description="Resize photos for web",
    )
    written = presets.save_preset(p, path=store_file)
    assert written == store_file

    loaded = presets.load_presets(store_file)
    assert "photos-1600" in loaded
    got = loaded["photos-1600"]
    assert got.tool == "image_processor"
    assert got.args == ["--op", "resize", "--max-size", "1600", "--workers", "4"]
    assert got.fields == {"max-size": "1600", "recursive": True}
    assert got.description == "Resize photos for web"

    # Filtering by tool works.
    assert list(presets.load_presets(store_file, tool="image_processor")) == ["photos-1600"]
    assert presets.load_presets(store_file, tool="vault") == {}

    assert presets.delete_preset("photos-1600", path=store_file) is True
    assert presets.delete_preset("photos-1600", path=store_file) is False
    assert presets.load_presets(store_file) == {}


def test_presets_validation_and_local_override(tmp_path, monkeypatch, data_dir):
    with pytest.raises(ValueError):
        presets.save_preset(presets.Preset(name="bad name!", tool="renamer"), path=str(tmp_path / "p.json"))
    with pytest.raises(ValueError):
        presets.save_preset(presets.Preset(name="ok", tool="nonexistent_tool"), path=str(tmp_path / "p.json"))

    monkeypatch.setattr(presets, "PRESETS_FILE", None)
    global_path = os.path.join(str(data_dir), "presets.json")
    presets.save_preset(presets.Preset(name="shared", tool="renamer", args=["--mode", "pattern"]), path=global_path)

    work = tmp_path / "project"
    work.mkdir()
    monkeypatch.chdir(work)
    local_path = str(work / "presets.toml")
    presets.save_preset(presets.Preset(name="shared", tool="renamer", args=["--mode", "date"]), path=local_path)

    resolved = presets.get_preset("shared")
    assert resolved is not None
    assert resolved.args == ["--mode", "date"], "local presets.toml must override global preset"


def test_preset_cli_save_list_show_run_delete_json(tmp_path, capsys):
    pfile = str(tmp_path / "presets.json")
    sample_dir = tmp_path / "files"
    sample_dir.mkdir()
    (sample_dir / "a.txt").write_text("hello", encoding="utf-8")

    # Save
    with pytest.raises(SystemExit) as exc:
        dispatch.main([
            "--json", "preset", "save", "rename-docs", "renamer",
            "--desc", "Number docs", "--file", pfile,
            "--", "--mode", "pattern", "--pattern", "doc_{:02d}",
        ])
    assert exc.value.code == 0
    saved = json.loads(capsys.readouterr().out)
    assert saved["ok"] is True
    assert saved["data"]["name"] == "rename-docs"

    # List
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "preset", "list", "--file", pfile])
    assert exc.value.code == 0
    listed = json.loads(capsys.readouterr().out)
    assert "rename-docs" in listed["data"]["presets"]

    # Show
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "preset", "show", "rename-docs", "--file", pfile])
    assert exc.value.code == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["data"]["tool"] == "renamer"

    # Run with extra positional arg (target directory) + --apply
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "preset", "run", "rename-docs", "--file", pfile, str(sample_dir), "--apply"])
    assert exc.value.code == 0
    ran = json.loads(capsys.readouterr().out)
    assert ran["ok"] is True
    assert (sample_dir / "doc_01.txt").exists()

    # Delete
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "preset", "delete", "rename-docs", "--file", pfile])
    assert exc.value.code == 0
    assert json.loads(capsys.readouterr().out)["data"]["deleted"] == "rename-docs"


def test_tui_preset_modal_saves_loads_deletes_and_skips_secrets(tmp_path, monkeypatch):
    store = str(tmp_path / "tui_presets.json")
    monkeypatch.setattr(presets, "PRESETS_FILE", store)

    # VaultScreen must never persist passwords into saved presets.
    async def check_vault_redacts():
        screen = VaultScreen()
        app = _ScreenHarness(screen)
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            screen.query_one("#path", Input).value = "/tmp/docs"
            screen.query_one("#password", Input).value = "TOP-SECRET-123!"
            screen.query_one("#password2", Input).value = "TOP-SECRET-123!"
            return screen._collect_form_fields()

    vault_fields = asyncio.run(check_vault_redacts())
    assert vault_fields["path"] == "/tmp/docs"
    assert "password" not in vault_fields
    assert "password2" not in vault_fields

    # Save a RenamerScreen preset via Ctrl+B, load it into a fresh screen, then delete it.
    async def save_and_load():
        screen1 = RenamerScreen()
        app1 = _ScreenHarness(screen1)
        async with app1.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            screen1.query_one("#dir", Input).value = "/tmp/photos"
            screen1.query_one("#pattern", Input).value = "trip_{:03d}"
            screen1.query_one("#apply", Switch).value = True
            await pilot.press("ctrl+b")
            await pilot.pause()
            assert isinstance(app1.screen, PresetModal)
            app1.screen.query_one("#preset-name", Input).value = "trip-batch"
            app1.screen.query_one("#preset-save-btn", Button).press()
            await pilot.pause()
            assert app1.screen is screen1

        screen2 = RenamerScreen()
        app2 = _ScreenHarness(screen2)
        async with app2.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            await pilot.press("ctrl+b")
            await pilot.pause()
            assert isinstance(app2.screen, PresetModal)
            app2.screen.query_one("#preset-load-btn", Button).press()
            await pilot.pause()
            loaded_vals = (
                screen2.query_one("#dir", Input).value,
                screen2.query_one("#pattern", Input).value,
                screen2.query_one("#apply", Switch).value,
            )
            # Re-open and delete the preset.
            await pilot.press("ctrl+b")
            await pilot.pause()
            app2.screen.query_one("#preset-del-btn", Button).press()
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            return loaded_vals

    assert asyncio.run(save_and_load()) == ("/tmp/photos", "trip_{:03d}", True)
    assert presets.load_presets(store) == {}


# ── Pipelines (Declarative TOML/JSON + CLI inline + ToolResult chaining) ─────
def test_pipeline_chains_web_clipper_summarizer_translator_end_to_end(tmp_path, monkeypatch, capsys):
    work_dir = tmp_path / "work"
    final_out = tmp_path / "final_es.md"

    # Stub web_clipper fetch, summarizer AI, and translator AI.
    monkeypatch.setattr(
        web_clipper,
        "_fetch",
        lambda url, timeout=20, max_bytes=0: "<html><head><title>Demo</title></head><body><article><p>Long article body for summary.</p></article></body></html>",
    )
    monkeypatch.setattr(
        summarizer,
        "get_provider",
        lambda *a, **kw: SimpleNamespace(name="stub", generate_text=lambda p, system=None: "Key summary bullet."),
    )
    monkeypatch.setattr(
        translator,
        "get_provider",
        lambda *a, **kw: SimpleNamespace(name="stub", generate_text=lambda p, system=None: "Resumen clave."),
    )

    pipe_file = tmp_path / "workflow.toml"
    pipe_file.write_text(
        f"""
name = "clip-sum-trans"
stop_on_error = true

[[steps]]
name = "clip"
tool = "web_clipper"
args = ["{{input}}", "--no-images"]

[[steps]]
name = "summarize"
tool = "summarizer"
args = ["{{prev_file}}", "--out", "{{work}}/summary.md"]

[[steps]]
name = "translate"
tool = "translator"
args = ["{{prev_file}}", "--lang", "Spanish", "--out", {json.dumps(str(final_out))}]
""",
        encoding="utf-8",
    )

    with pytest.raises(SystemExit) as exc:
        dispatch.main([
            "--json", "pipeline", "run", str(pipe_file),
            "--input", "https://example.com/post",
            "--work-dir", str(work_dir),
        ])
    assert exc.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["steps_run"] == 3
    assert (work_dir / "summary.md").read_text(encoding="utf-8") == "Key summary bullet."
    assert final_out.read_text(encoding="utf-8") == "Resumen clave."


def test_pipeline_preserves_format_braces_and_handles_stop_vs_continue(tmp_path, capsys):
    folder = tmp_path / "batch"
    folder.mkdir()
    (folder / "x.txt").write_text("one", encoding="utf-8")
    (folder / "y.txt").write_text("two", encoding="utf-8")
    manifest = tmp_path / "manifest.json"

    # `{:03d}` must survive untouched while `{input}` is substituted.
    with pytest.raises(SystemExit) as exc:
        dispatch.main([
            "--json", "pipeline", "exec",
            "renamer {input} --mode pattern --pattern item_{:03d} --apply",
            f"integrity create {{input}} --output {manifest}",
            f"integrity verify {{input}} --manifest {manifest}",
            "--input", str(folder),
        ])
    assert exc.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert (folder / "item_001.txt").exists()
    assert (folder / "item_002.txt").exists()
    assert manifest.exists()

    # Failing step stops by default...
    spec_stop = pipeline.parse_cli_steps([
        f"integrity verify {tmp_path / 'does_not_exist'}",
        f"integrity verify {folder} --manifest {manifest}",
    ], stop_on_error=True)
    res_stop = pipeline.run_pipeline(spec_stop)
    assert res_stop.ok is False
    assert res_stop.data["steps_run"] == 1

    # ...and continues when stop_on_error=False.
    spec_cont = pipeline.parse_cli_steps([
        f"integrity verify {tmp_path / 'does_not_exist'}",
        f"integrity verify {folder} --manifest {manifest}",
    ], stop_on_error=False)
    res_cont = pipeline.run_pipeline(spec_cont)
    assert res_cont.ok is False
    assert res_cont.data["steps_run"] == 2
    assert res_cont.data["steps"][1]["ok"] is True


def test_pipeline_respects_cancellation(tmp_path):
    ev = threading.Event()
    ev.set()
    spec = pipeline.parse_cli_steps([f"file_type {tmp_path}"])
    with cancel.scope(ev), pytest.raises(cancel.Cancelled):
        pipeline.run_pipeline(spec)


# ── Pure-Python Debounced Watch (`core/watch.py` + `atools watch`) ───────────
def test_is_temp_file_filters_in_progress_downloads():
    for temp_name in ("movie.mp4.part", "report.pdf.crdownload", "dl.tmp", "a.partial", "~$doc.docx", ".#lock"):
        assert watch.is_temp_file(temp_name) is True
    for real_name in ("report.pdf", "photo.jpg", "archive.tar.gz", "notes.txt"):
        assert watch.is_temp_file(real_name) is False


def test_directory_watcher_debounces_and_ignores_temp_files(tmp_path):
    watcher = watch.DirectoryWatcher(str(tmp_path), debounce=1.0, ignore_temp=True)
    assert watcher.poll(now=10.0) == []

    # In-progress download is completely ignored.
    partial = tmp_path / "video.mp4.crdownload"
    partial.write_bytes(b"12345")
    assert watcher.poll(now=12.0) == []

    # Real file arrives at t=13.0 -> pending, not yet settled at t=13.5.
    real = tmp_path / "clip.txt"
    real.write_text("part1", encoding="utf-8")
    assert watcher.poll(now=13.0) == []
    assert watcher.poll(now=13.5) == []

    # File keeps growing at t=13.8 -> debounce timer resets!
    real.write_text("part1+part2", encoding="utf-8")
    assert watcher.poll(now=13.8) == []
    assert watcher.poll(now=14.4) == []

    # Stable past t=14.8 -> fires exactly once.
    events = watcher.poll(now=14.9)
    assert len(events) == 1
    assert events[0].path == str(real)
    assert events[0].kind == "created"

    # Subsequent poll with no changes emits nothing.
    assert watcher.poll(now=16.0) == []

    # Delete and re-create triggers again cleanly.
    real.unlink()
    assert watcher.poll(now=17.0) == []
    real.write_text("fresh", encoding="utf-8")
    assert watcher.poll(now=18.0) == []
    recreated = watcher.poll(now=19.2)
    assert len(recreated) == 1 and recreated[0].kind == "created"


def test_watch_cli_tool_preset_pipeline_and_cancel(tmp_path, capsys):
    inbox = tmp_path / "inbox"
    inbox.mkdir()
    sample = inbox / "doc.txt"
    sample.write_text("hello watch", encoding="utf-8")

    # CLI watch invocation with JSON output and single-event cap.
    with pytest.raises(SystemExit) as exc:
        dispatch.main([
            "--json", "watch", str(inbox),
            "--existing", "--once", "--poll", "0.05", "--debounce", "0.0",
            "--tool", "file_type", "--", "{path}",
        ])
    assert exc.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["events"] == 1

    # Watch dispatching a saved preset.
    pfile = str(tmp_path / "watch_presets.json")
    presets.save_preset(
        presets.Preset(name="check-type", tool="file_type", args=["{path}"]),
        path=pfile,
    )
    res_preset = watch.run_watch(
        str(inbox),
        preset_name="check-type",
        preset_file=pfile,
        poll_interval=0.05,
        debounce=0.0,
        trigger_existing=True,
        max_events=1,
    )
    assert res_preset.ok is True
    assert res_preset.data["events"] == 1

    # Watch dispatching a declarative pipeline file.
    pipe_json = tmp_path / "pipe.json"
    pipe_json.write_text(
        json.dumps({"name": "watch-pipe", "steps": [{"tool": "file_type", "args": ["{input}"]}]}),
        encoding="utf-8",
    )
    res_pipe = watch.run_watch(
        str(inbox),
        pipeline_path=str(pipe_json),
        poll_interval=0.05,
        debounce=0.0,
        trigger_existing=True,
        max_events=1,
    )
    assert res_pipe.ok is True
    assert res_pipe.data["events"] == 1

    # Watch exits promptly when cooperative cancellation is already set.
    ev = threading.Event()
    ev.set()
    with cancel.scope(ev), pytest.raises(cancel.Cancelled):
        watch.run_watch(str(inbox), poll_interval=5.0, debounce=0.1)

    # Missing watch directory returns a clean failure result.
    bad = watch.run_watch(str(tmp_path / "no_such_dir"))
    assert bad.ok is False


# ── Completions include workflow subcommands ─────────────────────────────────
@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_completions_include_workflow_subcommands(shell):
    script = completions.generate_completion(shell)
    for cmd in ("preset", "pipeline", "watch"):
        assert cmd in script
    if shell == "bash" and os.name != "nt" and shutil.which("bash"):
        res = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        assert res.returncode == 0, res.stderr
