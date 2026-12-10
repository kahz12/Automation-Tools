"""What a screen hands to its tool, given what the user actually typed.

`test_screens_chrome` proves every screen mounts. This covers the step after:
the values that reach the tool, where stripping or a hidden switch changes the
meaning of what was entered.
"""
import asyncio
import os

import pytest
from textual.app import App
from textual.widgets import Input, RadioButton, Static, Switch

from automation_tools.cli import menu
from automation_tools.cli.menu import MENU_ENTRIES
from automation_tools.cli.screens import (
    ConverterScreen,
    MonitorScreen,
    PasswordScreen,
    PdfToolkitScreen,
    RenamerScreen,
    VaultScreen,
    WebClipperScreen,
    YoutubeScreen,
)
from automation_tools.cli.tui import AutomationApp


class _Harness(App):
    def __init__(self, screen):
        super().__init__()
        self._first = screen

    def on_mount(self):
        self.push_screen(self._first)


def _submit(screen, prepare, tools=None):
    """Fills the form with `prepare(screen)` and presses RUN; returns the tool kwargs.

    `tools`, when given, collects the functions RUN would have started.
    """
    captured = {}

    async def fake_run_tool(fn, **kwargs):
        if tools is not None:
            tools.append(fn)
        captured.update(kwargs)

    screen._run_tool = fake_run_tool

    async def go():
        app = _Harness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            prepare(screen)
            await pilot.pause()
            await screen.action_do_run()
            await pilot.pause()

    asyncio.run(go())
    return captured


def _fill_rename(old, new):
    def prepare(screen):
        screen.query_one("#rb-replace", RadioButton).value = True
        screen.query_one("#dir", Input).value = "/fake"
        screen.query_one("#old-text", Input).value = old
        screen.query_one("#new-text", Input).value = new
    return prepare


@pytest.mark.parametrize("old, new", [("_", " "), (" ", "_"), (" - ", "-")])
def test_rename_text_keeps_its_spaces(old, new):
    """The fields are read raw: stripping them would turn "_" -> " " into deleting "_"."""
    sent = _submit(RenamerScreen(), _fill_rename(old, new))
    assert (sent["old_text"], sent["new_text"]) == (old, new)


def _home(monkeypatch, tmp_path):
    # expanduser reads HOME on POSIX and USERPROFILE on Windows.
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))


def test_a_path_field_expands_the_home_directory(monkeypatch, tmp_path):
    """The shell expands ~ on the command line; the form has to do it itself."""
    _home(monkeypatch, tmp_path)

    def prepare(screen):
        _fill_rename("~", "x")(screen)
        screen.query_one("#dir", Input).value = "~/photos"

    sent = _submit(RenamerScreen(), prepare)
    assert sent["directory"] == os.path.expanduser("~/photos")
    assert not sent["directory"].startswith("~")
    assert sent["old_text"] == "~", "free text must stay literal"


def test_every_path_in_a_list_field_expands_the_home_directory(monkeypatch, tmp_path):
    _home(monkeypatch, tmp_path)

    def prepare(screen):
        screen.query_one("#rb-merge", RadioButton).value = True
        screen.query_one("#merge-input", Input).value = "~/a.pdf, ~/b.pdf"
        screen.query_one("#merge-out", Input).value = "~/out.pdf"

    sent = _submit(PdfToolkitScreen(), prepare)
    expected = [os.path.expanduser("~/a.pdf"), os.path.expanduser("~/b.pdf")]
    assert sent["inputs"].split(",") == expected
    assert sent["output_path"] == os.path.expanduser("~/out.pdf")


def test_rename_text_to_find_is_still_required():
    assert _submit(RenamerScreen(), _fill_rename("", "x")) == {}


def test_a_pdf_password_is_used_exactly_as_typed():
    def prepare(screen):
        screen.query_one("#rb-encrypt", RadioButton).value = True
        screen.query_one("#encrypt-input", Input).value = "/fake/a.pdf"
        screen.query_one("#encrypt-pwd", Input).value = " my pass "

    assert _submit(PdfToolkitScreen(), prepare)["password"] == " my pass "


def _pdf_form(op, fields):
    def prepare(screen):
        screen.query_one(f"#rb-{op}", RadioButton).value = True
        for field, value in fields.items():
            screen.query_one(f"#{field}", Input).value = value
    return prepare


@pytest.mark.parametrize("op, fields, tool, expected", [
    ("split", {"split-input": "/a.pdf"},
     "run_pdf_split", {"input_path": "/a.pdf", "output_dir": None}),
    ("extract", {"extract-input": "/a.pdf", "extract-pages": " 1-3,5 ", "extract-out": "/x.pdf"},
     "run_pdf_extract", {"input_path": "/a.pdf", "pages": "1-3,5", "output_path": "/x.pdf"}),
    ("rotate", {"rotate-input": "/a.pdf", "rotate-pages": "2"},
     "run_pdf_rotate", {"input_path": "/a.pdf", "angle": 90, "pages": "2", "output_path": None}),
    ("encrypt", {"encrypt-input": "/a.pdf", "encrypt-pwd": "pw", "encrypt-out": "/e.pdf"},
     "run_pdf_encrypt", {"input_path": "/a.pdf", "password": "pw", "output_path": "/e.pdf"}),
    ("decrypt", {"decrypt-input": "/a.pdf", "decrypt-pwd": " s "},
     "run_pdf_decrypt", {"input_path": "/a.pdf", "password": " s ", "output_path": None}),
])
def test_each_pdf_operation_runs_its_own_tool(op, fields, tool, expected):
    tools = []
    assert _submit(PdfToolkitScreen(), _pdf_form(op, fields), tools) == expected
    assert [fn.__name__ for fn in tools] == [tool]


def test_the_rotation_angle_comes_from_its_radio_set():
    def prepare(screen):
        _pdf_form("rotate", {"rotate-input": "/a.pdf"})(screen)
        screen.query_one("#rb-270", RadioButton).value = True

    assert _submit(PdfToolkitScreen(), prepare)["angle"] == 270


@pytest.mark.parametrize("op, fields, message", [
    ("merge", {"merge-out": "/o.pdf"}, "Provide PDF files or a folder."),
    ("merge", {"merge-input": " , ", "merge-out": "/o.pdf"}, "Provide PDF files or a folder."),
    ("merge", {"merge-input": "/a.pdf"}, "Output path is required."),
    ("split", {}, "PDF file is required."),
    ("extract", {"extract-pages": "1"}, "PDF file is required."),
    ("extract", {"extract-input": "/a.pdf"}, "Page selection is required."),
    ("rotate", {}, "PDF file is required."),
    ("encrypt", {"encrypt-pwd": "x"}, "PDF file is required."),
    ("encrypt", {"encrypt-input": "/a.pdf"}, "Password is required."),
    ("decrypt", {"decrypt-pwd": "x"}, "PDF file is required."),
])
def test_a_pdf_form_missing_a_field_says_so_and_runs_nothing(op, fields, message):
    screen = PdfToolkitScreen()
    errors = []
    screen._err = errors.append

    assert _submit(screen, _pdf_form(op, fields)) == {}
    assert errors == [message]


def test_a_password_to_evaluate_is_used_exactly_as_typed():
    def prepare(screen):
        screen.query_one("#rb-strength", RadioButton).value = True
        screen.query_one("#check-pwd", Input).value = " spaced "

    assert _submit(PasswordScreen(), prepare)["password"] == " spaced "


def test_a_hidden_shred_switch_cannot_delete_the_originals():
    """Shredding implies deleting, and the switch keeps its value while hidden."""
    def prepare(screen):
        screen.query_one("#path", Input).value = "/fake/x"
        screen.query_one("#password", Input).value = "Sup3r-Secret-Pass!"
        screen.query_one("#password2", Input).value = "Sup3r-Secret-Pass!"
        screen.query_one("#shred", Switch).value = True
        screen.query_one("#remove", Switch).value = False

    sent = _submit(VaultScreen(), prepare)
    assert (sent["remove_originals"], sent["shred"]) == (False, False)


def test_shredding_survives_when_deleting_is_on():
    def prepare(screen):
        screen.query_one("#path", Input).value = "/fake/x"
        screen.query_one("#password", Input).value = "Sup3r-Secret-Pass!"
        screen.query_one("#password2", Input).value = "Sup3r-Secret-Pass!"
        screen.query_one("#remove", Switch).value = True
        screen.query_one("#shred", Switch).value = True

    assert _submit(VaultScreen(), prepare)["shred"] is True


def test_a_malformed_youtube_url_is_a_form_error_not_a_crash():
    """urlparse raises on it, and an exception inside the RUN handler kills the app."""
    screen = YoutubeScreen()
    errors = []
    screen._err = errors.append

    def prepare(form):
        form.query_one("#url", Input).value = "https://[x"

    assert _submit(screen, prepare) == {}
    assert errors


def test_form_errors_are_shown_as_written():
    screen = VaultScreen()

    async def go():
        app = _Harness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            screen._err("Not found: /fake/[/x] [copy]")
            await pilot.pause()
            return str(screen.query_one("#error-msg", Static).render())

    assert "/fake/[/x] [copy]" in asyncio.run(go())


def _config_report(read_output, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    screen = MonitorScreen()
    captured = {}

    async def fake_run_tool(fn, **kwargs):
        captured["fn"] = fn

    screen._run_tool = fake_run_tool

    async def go():
        app = _Harness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            screen.query_one("#rb-config", RadioButton).value = True
            await pilot.pause()
            await screen.action_do_run()

    asyncio.run(go())
    captured["fn"]()
    return read_output()


def test_monitor_config_names_the_file_the_monitor_will_read(tmp_path, monkeypatch, data_dir, capsys):
    (tmp_path / "productos_a_monitorear.json").write_text("{}", encoding="utf-8")

    out = _config_report(lambda: capsys.readouterr().out, tmp_path, monkeypatch)

    # The path shown must be the one the monitor really reads, not the checkout's.
    assert str(tmp_path / "productos_a_monitorear.json") in out.replace("\n", "")
    assert "No config file yet" not in out


def test_monitor_config_does_not_promise_a_file_nothing_creates(tmp_path, monkeypatch, data_dir, capsys):
    from automation_tools.core import config

    monkeypatch.setattr(config, "get_project_root", lambda: str(tmp_path / "root"))

    out = _config_report(lambda: capsys.readouterr().out, tmp_path, monkeypatch)

    assert "No config file yet" in out
    assert "created on first run" not in out


@pytest.mark.parametrize("content", ["5", '[["x"]]', '{"a": 1}', '"text"', "not json"])
def test_a_damaged_history_file_is_an_empty_history(content, tmp_path, monkeypatch):
    """Valid JSON of the wrong shape must not stop the menu from opening."""
    history = tmp_path / "history.json"
    history.write_text(content, encoding="utf-8")
    monkeypatch.setattr(menu, "HISTORY_FILE", str(history))

    loaded = menu._load_history()
    assert loaded == []

    async def go():
        app = AutomationApp(MENU_ENTRIES, loaded)
        async with app.run_test() as pilot:
            await pilot.pause()

    asyncio.run(go())


def test_history_keeps_its_good_entries(tmp_path, monkeypatch):
    history = tmp_path / "history.json"
    history.write_text('["a", 1, null, "b"]', encoding="utf-8")
    monkeypatch.setattr(menu, "HISTORY_FILE", str(history))

    assert menu._load_history() == ["a", "b"]


def test_a_resize_reflows_the_home_screen():
    async def go():
        app = AutomationApp(MENU_ENTRIES, [])
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.resize_terminal(60, 30)
            await pilot.pause()
            return app.query(".card-grid").first().styles.grid_size_columns

    assert asyncio.run(go()) == 2


def test_a_resize_during_a_tool_reflows_the_home_screen():
    async def go():
        app = AutomationApp(MENU_ENTRIES, [])
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.push_screen(PasswordScreen())
            await pilot.pause()
            await pilot.resize_terminal(60, 30)
            await pilot.pause()
            await pilot.press("escape")
            await pilot.pause()
            return app.query(".card-grid").first().styles.grid_size_columns

    assert asyncio.run(go()) == 2


@pytest.mark.parametrize("key", ["q", "slash"])
def test_home_screen_keys_do_nothing_on_top_of_a_tool(key):
    """"q" with a radio list focused must not close the whole app, mid-run or not."""
    async def go():
        app = AutomationApp(MENU_ENTRIES, [])
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            app.push_screen(RenamerScreen())
            await pilot.pause()
            app.screen.query_one("#mode").focus()
            await pilot.pause()
            await pilot.press(key)
            await pilot.pause()
            return app._exit, type(app.screen)

    exited, screen = asyncio.run(go())
    assert not exited
    assert screen is RenamerScreen


def test_q_still_quits_from_the_home_screen():
    async def go():
        app = AutomationApp(MENU_ENTRIES, [])
        async with app.run_test(size=(120, 40)) as pilot:
            await pilot.pause()
            await pilot.press("q")
            await pilot.pause()
            return app._exit

    assert asyncio.run(go())


def test_switching_saving_off_saves_nothing_even_with_a_path_typed():
    def prepare(screen):
        screen.query_one("#url", Input).value = "https://example.com/article"
        screen.query_one("#out-path", Input).value = "article.md"
        screen.query_one("#save", Switch).value = False

    sent = _submit(WebClipperScreen(), prepare)
    assert (sent["save"], sent["out_path"]) == (False, None)


@pytest.mark.parametrize("field", ["#length", "#count-pwd"])
def test_a_number_field_that_is_not_a_number_is_a_form_error(field):
    """Falling back to the default would run the tool with a value nobody typed."""
    screen = PasswordScreen()
    errors = []
    screen._err = errors.append

    def prepare(form):
        form.query_one(field, Input).value = "1O"

    assert _submit(screen, prepare) == {}
    assert errors and "whole number" in errors[0]


def test_a_hidden_number_field_is_not_validated():
    """Quality is off screen for PNG, so whatever it holds must not block the run."""
    def prepare(screen):
        screen.query_one("#path", Input).value = "/fake/a.jpg"
        screen.query_one("#quality", Input).value = "high"

    assert _submit(ConverterScreen(), prepare)["quality"] == 85


# ── form options that mirror command-line flags ───────────────────────────
def test_the_renamer_can_restart_the_sequence_and_pick_a_date_format():
    def restart(screen):
        screen.query_one("#dir", Input).value = "/fake"
        screen.query_one("#rb-seq-restart", RadioButton).value = True

    assert _submit(RenamerScreen(), restart)["continue_sequence"] is False

    def by_date(screen):
        screen.query_one("#dir", Input).value = "/fake"
        screen.query_one("#rb-fecha", RadioButton).value = True
        screen.query_one("#date-format", Input).value = "%Y%m%d"

    assert _submit(RenamerScreen(), by_date)["date_format"] == "%Y%m%d"


def test_an_ai_screen_forwards_the_model_and_clears_it_on_a_new_provider():
    from automation_tools.cli.screens import SummarizerScreen

    def prepare(screen):
        screen.query_one("#filepath", Input).value = "/fake/a.pdf"
        screen.query_one("#model", Input).value = "my-model"

    assert _submit(SummarizerScreen(), prepare)["model"] == "my-model"

    def switch_provider(screen):
        screen.query_one("#model", Input).value = "my-model"
        select = screen.query_one("#provider")
        screen.refresh_provider_key_field(str(select.value))
        screen.query_one("#filepath", Input).value = "/fake/a.pdf"

    assert _submit(SummarizerScreen(), switch_provider)["model"] is None


def test_image_quality_reaches_every_operation():
    from automation_tools.cli.screens import ImageProcessorScreen

    def prepare(screen):
        screen.query_one("#path", Input).value = "/fake"
        screen.query_one("#rb-watermark", RadioButton).value = True
        screen.query_one("#wm-text", Input).value = "wm"
        screen.query_one("#quality", Input).value = "55"

    assert _submit(ImageProcessorScreen(), prepare)["quality"] == 55


def test_the_monitor_takes_an_interval_and_can_show_the_history():
    from automation_tools.tools import monitor

    def loop(screen):
        screen.query_one("#rb-loop", RadioButton).value = True
        screen.query_one("#interval", Input).value = "15"

    assert _submit(MonitorScreen(), loop) == {"interval_minutes": 15}

    screen = MonitorScreen()
    called = []

    async def fake_run_tool(fn, **kwargs):
        called.append(fn)

    screen._run_tool = fake_run_tool

    async def go():
        app = _Harness(screen)
        async with app.run_test() as pilot:
            await pilot.pause()
            screen.query_one("#rb-history", RadioButton).value = True
            await pilot.pause()
            await screen.action_do_run()

    asyncio.run(go())
    assert called == [monitor.mostrar_historial]


def test_instagram_reads_the_login_from_a_browser_instead_of_the_cookies_file(tmp_path):
    from automation_tools.cli.screens import InstagramScreen

    cookies = tmp_path / "cookies.txt"
    cookies.write_text("# Netscape HTTP Cookie File\n")

    def prepare(screen):
        screen.query_one("#url", Input).value = "@someone"
        screen.query_one("#cookies", Input).value = str(cookies)
        screen.query_one("#browser").value = "firefox"
        screen.query_one("#out-dir", Input).value = str(tmp_path)

    sent = _submit(InstagramScreen(), prepare)
    assert (sent["browser"], sent["cookies"], sent["output_dir"]) == ("firefox", None, str(tmp_path))


def test_password_options_reach_the_generators():
    def no_upper_no_digits(screen):
        screen.query_one("#upper", Switch).value = False
        screen.query_one("#digits", Switch).value = False

    sent = _submit(PasswordScreen(), no_upper_no_digits)
    assert (sent["use_uppercase"], sent["use_digits"]) == (False, False)

    def custom_separator(screen):
        screen.query_one("#rb-phrase", RadioButton).value = True
        screen.query_one("#rb-sep-custom", RadioButton).value = True
        screen.query_one("#sep-custom", Input).value = "+"

    assert _submit(PasswordScreen(), custom_separator)["separator"] == "+"

    def copy(screen):
        screen.query_one("#rb-copy", RadioButton).value = True
        screen.query_one("#copy-pwd", Input).value = " pass "

    assert _submit(PasswordScreen(), copy) == {"password": " pass "}
