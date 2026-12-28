"""Tests for TUI fuzzy search, PathPickerModal, form validation, shell completions,
deep-linking, CLI/TUI parity, and AI text tools."""
from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess  # nosec B404 - runs bash -n syntax check on generated script
from types import SimpleNamespace

import pytest
from textual.app import App
from textual.widgets import Button, DirectoryTree, Input, RadioButton, Static

from automation_tools.cli import completions, dispatch, menu
from automation_tools.cli.menu import MENU_ENTRIES
from automation_tools.cli.screens import (
    ArchiverScreen,
    CleanerScreen,
    DuplicatesScreen,
    EnvManagerScreen,
    FlacCheckScreen,
    OrganizerScreen,
    PasswordScreen,
    PathPickerModal,
    PdfToolkitScreen,
    RenamerScreen,
    SimilarImagesScreen,
    VaultScreen,
)
from automation_tools.cli.screens.base import _split_path_list
from automation_tools.cli.tui import AutomationApp, ToolCard, fuzzy_match_score
from automation_tools.core.registry import TOOLS
from automation_tools.tools import (
    monitor,
    organizer,
    readme_generator,
    summarizer,
    translator,
)


class _ScreenHarness(App):
    def __init__(self, screen):
        super().__init__()
        self._first = screen

    def on_mount(self) -> None:
        self.push_screen(self._first)


# ── Fuzzy search ─────────────────────────────────────────────────────────────
def test_fuzzy_match_score_variants():
    cands = ["FLAC Authenticity Checker", "flac_check", "lossless", "audio", "espectrograma"]
    assert fuzzy_match_score("", cands) == 1.0
    assert fuzzy_match_score("flac_check", cands) == 1.0
    assert fuzzy_match_score("flchk", cands) is not None
    assert fuzzy_match_score("flac audio", cands) is not None
    # Typo tolerance
    assert fuzzy_match_score("lossles", cands) is not None
    # Unrelated query does not match
    assert fuzzy_match_score("zzzznotfound", cands) is None
    # Special extra/status tokens
    assert fuzzy_match_score("extra:media", cands, extra="media", available=True) is not None
    assert fuzzy_match_score("extra:pdf", cands, extra="media", available=True) is None
    assert fuzzy_match_score("missing", cands, extra="media", available=False) is not None
    assert fuzzy_match_score("missing", cands, extra="media", available=True) is None
    assert fuzzy_match_score("installed", cands, extra="media", available=True) is not None
    assert fuzzy_match_score("installed", cands, extra="media", available=False) is None


def test_tui_fuzzy_search_filters_by_slug_and_subsequence():
    async def go():
        app = AutomationApp(MENU_ENTRIES, [])
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            search = app.query_one("#search", Input)
            search.value = "flchk"
            await pilot.pause()
            visible = [c.raw_label for c in app.query(ToolCard) if c.display]
            assert any("FLAC" in lbl for lbl in visible)
            assert not app.query_one("#empty").display

            search.value = "zzzz_impossible_query_999"
            await pilot.pause()
            assert [c for c in app.query(ToolCard) if c.display] == []
            assert app.query_one("#empty").display

    asyncio.run(go())


# ── PathPickerModal & Ctrl+O integration ─────────────────────────────────────
def test_ctrl_o_opens_path_picker_and_fills_focused_input(tmp_path):
    target_file = tmp_path / "sample.txt"
    target_file.write_text("hello", encoding="utf-8")

    async def go():
        screen = RenamerScreen()
        app = _ScreenHarness(screen)
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            dir_input = screen.query_one("#dir", Input)
            dir_input.value = str(tmp_path)
            dir_input.focus()
            await pilot.pause()

            await pilot.press("ctrl+o")
            await pilot.pause()
            assert isinstance(app.screen, PathPickerModal)

            # Confirm the highlighted root path via the Select button.
            picker = app.screen
            picker.query_one("#pick-select-btn", Button).press()
            await pilot.pause()

            assert app.screen is screen
            return dir_input.value

    picked = asyncio.run(go())
    assert picked == str(tmp_path)


def test_ctrl_o_quotes_commas_in_multi_path_field_and_blocks_password_fields(tmp_path):
    comma_file = tmp_path / "Smith, John.pdf"
    comma_file.write_bytes(b"%PDF-1.4")

    async def go_multi():
        screen = PdfToolkitScreen()
        app = _ScreenHarness(screen)
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            inp = screen.query_one("#merge-input", Input)
            inp.value = str(tmp_path / "first.pdf")
            inp.focus()
            await pilot.pause()
            screen.action_browse_path()
            await pilot.pause()
            assert isinstance(app.screen, PathPickerModal)
            # Simulate selecting a file whose name has a comma.
            app.screen.dismiss(str(comma_file))
            await pilot.pause()
            return inp.value, screen._plist(inp)

    raw_val, parsed = asyncio.run(go_multi())
    assert f'"{comma_file}"' in raw_val
    assert parsed == [str(tmp_path / "first.pdf"), str(comma_file)]

    async def go_password():
        screen = VaultScreen()
        app = _ScreenHarness(screen)
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            pwd = screen.query_one("#password", Input)
            pwd.focus()
            await pilot.pause()
            screen.action_browse_path()
            await pilot.pause()
            return type(app.screen), str(screen.query_one("#error-msg", Static).render())

    active_cls, err_msg = asyncio.run(go_password())
    assert active_cls is VaultScreen
    assert "Focus a path field" in err_msg


def test_path_picker_parent_and_cancel(tmp_path):
    sub = tmp_path / "nested"
    sub.mkdir()

    async def go():
        screen = RenamerScreen()
        app = _ScreenHarness(screen)
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            dir_input = screen.query_one("#dir", Input)
            dir_input.value = str(sub)
            dir_input.focus()
            await pilot.pause()
            screen.action_browse_path()
            await pilot.pause()
            picker = app.screen
            assert isinstance(picker, PathPickerModal)
            picker.action_go_up()
            await pilot.pause()
            assert str(picker.query_one("#picker-tree", DirectoryTree).path) == str(tmp_path)
            await pilot.press("escape")
            await pilot.pause()
            return app.screen is screen, dir_input.value

    returned, val = asyncio.run(go())
    assert returned is True
    assert val == str(sub)


# ── Strict numeric range validation & safe multi-path parsing ────────────────
def test_tool_screen_int_rejects_out_of_range_instead_of_clamping():
    errors = []

    async def go():
        screen = PasswordScreen()
        screen._err = errors.append
        app = _ScreenHarness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            inp = screen.query_one("#length", Input)
            inp.value = "2"
            low_res = screen._int(inp, "Length", 16, 4, 128)
            inp.value = "999"
            high_res = screen._int(inp, "Length", 16, 4, 128)
            inp.value = "64"
            ok_res = screen._int(inp, "Length", 16, 4, 128)
            return low_res, high_res, ok_res

    low_res, high_res, ok_res = asyncio.run(go())
    assert low_res is None
    assert high_res is None
    assert ok_res == 64
    assert len(errors) == 2
    assert "between 4 and 128" in errors[0]
    assert "not 999" in errors[1]


def test_split_path_list_handles_commas_escapes_semicolons_and_newlines(monkeypatch, tmp_path):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))

    assert _split_path_list("~/a.pdf, ~/b.pdf") == [
        os.path.expanduser("~/a.pdf"),
        os.path.expanduser("~/b.pdf"),
    ]
    assert _split_path_list('"/tmp/Smith, John.pdf", /tmp/other.pdf') == [
        "/tmp/Smith, John.pdf",
        "/tmp/other.pdf",
    ]
    assert _split_path_list(r"/tmp/a\,b.pdf, /tmp/c.pdf") == [
        "/tmp/a,b.pdf",
        "/tmp/c.pdf",
    ]
    assert _split_path_list("/tmp/a,1.pdf; /tmp/b,2.pdf") == [
        "/tmp/a,1.pdf",
        "/tmp/b,2.pdf",
    ]
    assert _split_path_list("/tmp/a,1.pdf\n/tmp/b.pdf") == [
        "/tmp/a,1.pdf",
        "/tmp/b.pdf",
    ]
    assert _split_path_list(" , ") == []


# ── Shell completions ────────────────────────────────────────────────────────
def test_introspect_tool_options_extracts_real_flags_and_subcommands():
    v_flags, v_subs = completions.introspect_tool_options("vault")
    assert "--shred" in v_flags
    assert "encrypt" in v_subs and "decrypt" in v_subs

    p_flags, p_subs = completions.introspect_tool_options("pdf_builder")
    assert "--page-size" in p_flags
    assert {"document", "images", "merge"}.issubset(set(p_subs))

    m_flags, _ = completions.introspect_tool_options("monitor")
    assert "--config" in m_flags and "--now" in m_flags

    o_flags, _ = completions.introspect_tool_options("organizer")
    assert "--dir" in o_flags and "--history" in o_flags


@pytest.mark.parametrize("shell", ["bash", "zsh", "fish"])
def test_generate_completion_covers_all_tools(shell):
    script = completions.generate_completion(shell)
    for spec in TOOLS:
        assert spec.slug in script
    assert "atools" in script
    assert "automation-tools" in script
    if shell == "bash" and os.name != "nt" and shutil.which("bash"):
        res = subprocess.run(["bash", "-n"], input=script, text=True, capture_output=True)
        assert res.returncode == 0, res.stderr


def test_dispatch_completions_subcommand(capsys):
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["completions", "bash"])
    assert exc.value.code == 0
    assert "_atools_complete" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "completions", "fish"])
    assert exc.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["shell"] == "fish"
    assert "complete -c atools" in payload["script"]

    with pytest.raises(SystemExit) as exc:
        dispatch.main(["completions"])
    assert exc.value.code == 0
    assert "bash" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        dispatch.main(["completions", "powershell_nope"])
    assert exc.value.code == 2


# ── Deep-linking (`automation-tools <tool>`) ─────────────────────────────────
def test_tui_deep_link_opens_tool_and_escape_returns_home():
    async def go():
        app = AutomationApp(MENU_ENTRIES, [], initial_tool="flac_check")
        async with app.run_test(size=(100, 35)) as pilot:
            await pilot.pause()
            await pilot.pause()
            on_tool = isinstance(app.screen, FlacCheckScreen)
            await pilot.press("escape")
            await pilot.pause()
            back_home = len(app.screen_stack) == 1
            return on_tool, back_home

    on_tool, back_home = asyncio.run(go())
    assert on_tool is True
    assert back_home is True


def test_main_menu_deep_link_cli_options(monkeypatch, capsys):
    with pytest.raises(SystemExit) as exc:
        menu.main_menu(["--list"])
    assert exc.value.code == 0
    assert "flac_check" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        menu.main_menu(["--help"])
    assert exc.value.code == 0
    assert "automation-tools" in capsys.readouterr().out

    with pytest.raises(SystemExit) as exc:
        menu.main_menu(["vaul"])
    assert exc.value.code == 2
    assert "vault" in capsys.readouterr().out

    launched = {}

    class _FakeApp:
        def __init__(self, entries, hist, record_use=None, initial_tool=None):
            launched["initial_tool"] = initial_tool

        def run(self):
            launched["ran"] = True

    import automation_tools.cli.tui as tui_mod
    monkeypatch.setattr(tui_mod, "AutomationApp", _FakeApp)
    menu.main_menu(["vault"])
    assert launched == {"initial_tool": "vault", "ran": True}


# ── CLI ↔ TUI parity gaps ────────────────────────────────────────────────────
def test_organizer_history_and_dir_cli_json(tmp_path, monkeypatch, capsys):
    target = tmp_path / "inbox"
    target.mkdir()
    (target / "doc.pdf").write_bytes(b"%PDF-1.4")
    hdir = tmp_path / "hist"
    monkeypatch.setattr(organizer, "HISTORY_DIR", str(hdir))

    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "organizer", "--dir", str(target)])
    assert exc.value.code == 0
    res = json.loads(capsys.readouterr().out)
    assert res["ok"] is True
    assert res["data"]["moved"] == 1

    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "organizer", "--history"])
    assert exc.value.code == 0
    hist_res = json.loads(capsys.readouterr().out)
    assert hist_res["ok"] is True
    assert len(hist_res["data"]["history"]) == 1


def test_monitor_config_show_and_custom_path(tmp_path, monkeypatch, capsys):
    custom_cfg = tmp_path / "my_products.json"
    custom_cfg.write_text(
        json.dumps({"products": [{"name": "Widget", "url": "https://example.com/p"}], "settings": {}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "prices.db"))

    # --config with no value shows resolved path (even in --json mode).
    monkeypatch.chdir(tmp_path)
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["monitor", "--config", "--json"])
    assert exc.value.code == 0
    info = json.loads(capsys.readouterr().out)
    assert info["ok"] is True
    assert "exists" in info["data"]

    # --config <path> --now loads that exact file.
    checked = []
    monkeypatch.setattr(monitor, "check_price", lambda p, s: checked.append(p["name"]))
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["--json", "monitor", "--config", str(custom_cfg), "--now"])
    assert exc.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert checked == ["Widget"]


def test_renamer_preview_cli_flag(tmp_path, capsys):
    (tmp_path / "a.txt").write_text("1", encoding="utf-8")
    (tmp_path / "b.txt").write_text("2", encoding="utf-8")

    with pytest.raises(SystemExit) as exc:
        dispatch.main(["renamer", str(tmp_path), "--mode", "pattern", "--pattern", "doc_{:02d}", "--preview"])
    assert exc.value.code == 0
    assert (tmp_path / "a.txt").exists()  # dry-run preview changes nothing

    with pytest.raises(SystemExit) as exc:
        dispatch.main([
            "renamer", str(tmp_path), "--mode", "pattern",
            "--pattern", "doc_{:02d}", "--apply", "--preview", "--yes",
        ])
    assert exc.value.code == 0
    assert (tmp_path / "doc_01.txt").exists()
    assert (tmp_path / "doc_02.txt").exists()


def test_vault_screen_uses_at_vault_password_env(monkeypatch):
    monkeypatch.setenv("AT_VAULT_PASSWORD", "Sup3r-Env-Vault-Pass!")
    captured = {}

    async def go(action_id: str, override_pwd: str = ""):
        screen = VaultScreen()

        async def fake_run(fn, **kwargs):
            captured.clear()
            captured.update(kwargs)

        screen._run_tool = fake_run
        app = _ScreenHarness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            placeholder = screen.query_one("#password", Input).placeholder
            screen.query_one(action_id, RadioButton).value = True
            screen.query_one("#path", Input).value = "/fake/secret"
            if override_pwd:
                screen.query_one("#password", Input).value = override_pwd
                screen.query_one("#password2", Input).value = override_pwd
            await pilot.pause()
            await screen.action_do_run()
            await pilot.pause()
            return placeholder, dict(captured)

    placeholder, enc = asyncio.run(go("#rb-encrypt"))
    assert "AT_VAULT_PASSWORD" in placeholder
    assert enc["password"] == "Sup3r-Env-Vault-Pass!"
    assert enc["action"] == "encrypt"

    _, dec = asyncio.run(go("#rb-decrypt"))
    assert dec["password"] == "Sup3r-Env-Vault-Pass!"
    assert dec["action"] == "decrypt"

    _, overridden = asyncio.run(go("#rb-encrypt", override_pwd="Typed-Strong-Pass!9"))
    assert overridden["password"] == "Typed-Strong-Pass!9"


# ── AI text tools: summarizer, translator, readme_generator ──────────────────
def test_summarizer_error_paths_and_cli(tmp_path, monkeypatch):
    assert summarizer.run_summarizer(str(tmp_path / "missing.txt")) is False

    bad_ext = tmp_path / "file.xyz"
    bad_ext.write_text("data", encoding="utf-8")
    assert summarizer.run_summarizer(str(bad_ext)) is False

    empty_file = tmp_path / "empty.txt"
    empty_file.write_text("", encoding="utf-8")
    assert summarizer.run_summarizer(str(empty_file)) is False

    doc = tmp_path / "notes.md"
    doc.write_text("Important project notes.\n\nSecond paragraph.", encoding="utf-8")
    out = tmp_path / "sum.md"

    class _StubAI:
        name = "stub"

        def generate_text(self, prompt, system=None):
            assert "French" in (system or "")
            return "# Résumé\n- Point 1"

    monkeypatch.setattr(summarizer, "get_provider", lambda *a, **kw: _StubAI())
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["summarizer", str(doc), "--lang", "French", "--out", str(out)])
    assert exc.value.code == 0
    assert "Résumé" in out.read_text(encoding="utf-8")

    # Provider returning None fails cleanly.
    monkeypatch.setattr(
        summarizer, "get_provider",
        lambda *a, **kw: SimpleNamespace(name="stub", generate_text=lambda *a, **k: None),
    )
    assert summarizer.run_summarizer(str(doc)) is False


def test_translator_dedup_cache_failures_and_cli(tmp_path, monkeypatch):
    assert translator.run_translator(str(tmp_path / "missing.txt"), "Spanish") is False

    bad_ext = tmp_path / "image.png"
    bad_ext.write_bytes(b"\x89PNG")
    assert translator.run_translator(str(bad_ext), "Spanish") is False

    # Two identical chunks separated by blank lines -> cached, only 1 provider call.
    monkeypatch.setattr(translator, "CHUNK_CHARS", 30)
    src = tmp_path / "dup.txt"
    src.write_text("Hello repeated paragraph.\n\nHello repeated paragraph.", encoding="utf-8")
    calls = []

    class _DedupAI:
        name = "stub"

        def generate_text(self, prompt, system=None):
            calls.append(prompt)
            return "Hola párrafo repetido."

    monkeypatch.setattr(translator, "get_provider", lambda *a, **kw: _DedupAI())
    out = tmp_path / "dup_es.txt"
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["translator", str(src), "--lang", "Spanish", "--out", str(out)])
    assert exc.value.code == 0
    assert len(calls) == 1
    assert out.read_text(encoding="utf-8").count("Hola párrafo repetido.") == 2

    # Partial failure must NOT write an incomplete output file.
    fail_out = tmp_path / "partial.txt"
    src2 = tmp_path / "two.txt"
    src2.write_text("First distinct chunk here.\n\nSecond distinct chunk here.", encoding="utf-8")
    counter = {"n": 0}

    class _HalfFailAI:
        name = "stub"

        def generate_text(self, prompt, system=None):
            counter["n"] += 1
            return "Primero" if counter["n"] == 1 else None

    monkeypatch.setattr(translator, "get_provider", lambda *a, **kw: _HalfFailAI())
    assert translator.run_translator(str(src2), "Spanish", out_path=str(fail_out)) is False
    assert not fail_out.exists()


def test_readme_generator_edge_cases_and_cli(tmp_path, monkeypatch):
    assert readme_generator.run_readme_generator(str(tmp_path / "nope")) is False

    # Empty project language detection returns None.
    empty = tmp_path / "empty"
    empty.mkdir()
    assert readme_generator.detect_primary_language(str(empty)) is None

    # Rust stack marker + bounded project tree + English TOC injection.
    rust_dir = tmp_path / "rust_proj"
    rust_dir.mkdir()
    (rust_dir / "Cargo.toml").write_text('[package]\nname = "demo"\n', encoding="utf-8")
    (rust_dir / "src").mkdir()
    (rust_dir / "src" / "main.rs").write_text('fn main() { println!("hi"); }\n', encoding="utf-8")
    assert readme_generator.detect_primary_language(str(rust_dir)) == "Rust"

    # Truncation guard on tree entries.
    many = tmp_path / "many"
    many.mkdir()
    for i in range(12):
        (many / f"f{i:02d}.py").write_text("x=1\n", encoding="utf-8")
    tree = readme_generator.get_project_tree(str(many), max_entries=5)
    assert "truncated" in tree

    # CLI run with English output injects "Table of Contents" and strips outer fence.
    class _ReadmeAI:
        name = "stub"

        def generate_text(self, prompt, system=None):
            assert "cargo build" in (system or "")
            return "```markdown\n# Demo\n\n## Features\n- Fast\n\n## Table of Contents\n- Skip\n```"

    monkeypatch.setattr(readme_generator, "get_provider", lambda *a, **kw: _ReadmeAI())
    out = tmp_path / "README_OUT.md"
    with pytest.raises(SystemExit) as exc:
        dispatch.main(["readme_generator", str(rust_dir), "--lang", "English", "--out", str(out)])
    assert exc.value.code == 0
    written = out.read_text(encoding="utf-8")
    assert written.startswith("# Demo")
    assert "## Table of Contents" in written
    assert "- [Features](#features)" in written
    assert "```" not in written

    # Empty AI reply fails cleanly.
    monkeypatch.setattr(
        readme_generator, "get_provider",
        lambda *a, **kw: SimpleNamespace(name="stub", generate_text=lambda *a, **k: None),
    )
    assert readme_generator.run_readme_generator(str(rust_dir), out_path=str(tmp_path / "bad.md")) is False


# ── Headless Textual Pilot submission tests across additional screens ────────
def _pilot_submit(screen, prepare):
    captured = {}

    async def fake_run(fn, **kwargs):
        captured["fn"] = fn.__name__
        captured["kwargs"] = kwargs

    screen._run_tool = fake_run

    async def go():
        app = _ScreenHarness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            prepare(screen)
            await pilot.pause()
            await screen.action_do_run()
            await pilot.pause()

    asyncio.run(go())
    return captured


def test_headless_pilot_file_and_security_screens():
    # OrganizerScreen: organize with skip policy, and undo
    res = _pilot_submit(
        OrganizerScreen(),
        lambda s: setattr(s.query_one("#rb-skip", RadioButton), "value", True),
    )
    assert res["fn"] == "run_download_organizer"
    assert res["kwargs"]["collision_policy"] == "skip"

    undo_res = _pilot_submit(
        OrganizerScreen(),
        lambda s: setattr(s.query_one("#rb-undo", RadioButton), "value", True),
    )
    assert undo_res["fn"] == "undo_last"

    # DuplicatesScreen
    dup_res = _pilot_submit(
        DuplicatesScreen(),
        lambda s: setattr(s.query_one("#dir", Input), "value", "/tmp/scan"),
    )
    assert dup_res["fn"] == "run_duplicate_finder"
    assert dup_res["kwargs"]["directory"] == "/tmp/scan"

    # SimilarImagesScreen (including strict threshold range check)
    sim_res = _pilot_submit(
        SimilarImagesScreen(),
        lambda s: (
            setattr(s.query_one("#dir", Input), "value", "/tmp/pics"),
            setattr(s.query_one("#threshold", Input), "value", "8"),
        ),
    )
    assert sim_res["fn"] == "run_similar_images"
    assert sim_res["kwargs"]["threshold"] == 8

    # CleanerScreen
    clean_res = _pilot_submit(
        CleanerScreen(),
        lambda s: setattr(s.query_one("#dir", Input), "value", "/tmp/clean"),
    )
    assert clean_res["fn"] == "run_space_cleaner"

    # ArchiverScreen (create with comma-safe _plist)
    arch_res = _pilot_submit(
        ArchiverScreen(),
        lambda s: (
            setattr(s.query_one("#create-sources", Input), "value", '"/tmp/a,1.txt", /tmp/b.txt'),
            setattr(s.query_one("#create-output", Input), "value", "/tmp/out.zip"),
        ),
    )
    assert arch_res["fn"] == "run_archiver"
    assert arch_res["kwargs"]["sources"] == ["/tmp/a,1.txt", "/tmp/b.txt"]

    # EnvManagerScreen (scan)
    env_res = _pilot_submit(
        EnvManagerScreen(),
        lambda s: (
            setattr(s.query_one("#rb-scan", RadioButton), "value", True),
            setattr(s.query_one("#target-path", Input), "value", "/tmp/proj"),
        ),
    )
    assert env_res["fn"] == "run_env_manager"
    assert env_res["kwargs"]["action"] == "scan"

    # FlacCheckScreen
    flac_res = _pilot_submit(
        FlacCheckScreen(),
        lambda s: (
            setattr(s.query_one("#path", Input), "value", "/tmp/music"),
            setattr(s.query_one("#seconds", Input), "value", "15"),
        ),
    )
    assert flac_res["fn"] == "run_flac_check"
    assert flac_res["kwargs"]["seconds"] == 15

