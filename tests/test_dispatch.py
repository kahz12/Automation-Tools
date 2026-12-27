"""Tests for the `atools` command.

The point of this entry point is that every tool is reachable after
`pip install`; running a module file by path only works from a checkout.
"""
import sys
import json

import pytest

from automation_tools.cli import dispatch


def test_every_tool_module_is_listed():
    names = dispatch.available_tools()
    assert "vault" in names and "pdf_builder" in names
    assert not any(n.startswith("_") for n in names)


def test_every_listed_tool_can_actually_be_dispatched():
    """A name in the catalogue with no main() would be a dead menu entry."""
    import importlib

    missing = [
        name for name in dispatch.available_tools()
        if not hasattr(importlib.import_module(f"automation_tools.tools.{name}"), "main")
    ]
    assert missing == []


def test_no_arguments_prints_the_catalogue(capsys):
    with pytest.raises(SystemExit) as excinfo:
        dispatch.main([])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "vault" in out
    # `[options]` is rich markup unless it is escaped; unescaped, it vanishes.
    assert "[options]" in out


def test_an_unknown_tool_suggests_the_closest_name(capsys):
    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["vaul"])
    assert excinfo.value.code == 2
    assert "vault" in capsys.readouterr().out


def test_arguments_reach_the_tool_and_the_program_name_reads_right(monkeypatch):
    seen = {}

    def fake_main():
        seen["argv"] = list(sys.argv)
        raise SystemExit(0)

    from automation_tools.tools import vault
    monkeypatch.setattr(vault, "main", fake_main)

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["vault", "/fake/x", "encrypt", "--shred"])
    assert excinfo.value.code == 0
    assert seen["argv"] == ["atools vault", "/fake/x", "encrypt", "--shred"]


def test_returning_false_becomes_a_nonzero_exit(monkeypatch):
    from automation_tools.tools import vault
    monkeypatch.setattr(vault, "main", lambda: False)

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["vault"])
    assert excinfo.value.code == 1


def test_interrupting_a_tool_exits_the_conventional_way(monkeypatch):
    def fake_main():
        raise KeyboardInterrupt

    from automation_tools.tools import vault
    monkeypatch.setattr(vault, "main", fake_main)

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["vault"])
    assert excinfo.value.code == 130


def test_json_mode_wraps_tool_output_and_exit_code(monkeypatch, capsys):
    def fake_main():
        print("done")
        raise SystemExit(0)

    from automation_tools.tools import vault
    monkeypatch.setattr(vault, "main", fake_main)

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["vault", "--json"])
    assert excinfo.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["tool"] == "vault"
    assert payload["ok"] is True
    assert payload["exit_code"] == 0
    assert payload["output"] == "done\n"


def test_json_mode_keeps_failures_machine_readable(monkeypatch, capsys):
    def fake_main():
        raise SystemExit(2)

    from automation_tools.tools import vault
    monkeypatch.setattr(vault, "main", fake_main)

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["--json", "vault"])
    assert excinfo.value.code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert payload["exit_code"] == 2


def test_json_unknown_tool_has_no_human_noise(capsys):
    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["--json", "vaul"])
    assert excinfo.value.code == 2
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "vault" in payload["error"]


def test_a_tool_sees_the_keys_in_dotenv(tmp_path, monkeypatch, data_dir):
    """The README promises .env works from the command line, not only from the menu."""
    import os

    monkeypatch.setenv("AT_DISPATCH_PROBE", "")
    monkeypatch.delenv("AT_DISPATCH_PROBE")
    (tmp_path / ".env").write_text("AT_DISPATCH_PROBE=loaded\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    seen = {}

    def fake_main():
        seen["value"] = os.environ.get("AT_DISPATCH_PROBE")

    from automation_tools.tools import vault
    monkeypatch.setattr(vault, "main", fake_main)

    with pytest.raises(SystemExit):
        dispatch.main(["vault"])
    assert seen["value"] == "loaded"


def test_json_mode_answers_no_instead_of_waiting_on_a_hidden_prompt(monkeypatch, capsys):
    from automation_tools.core import prompt
    from automation_tools.tools import vault

    def must_not_ask(*_args, **_kwargs):
        raise AssertionError("a prompt was shown while stdout is captured")

    def fake_main():
        print("answer:", prompt.confirm("Delete everything?", default=True))

    monkeypatch.setattr(prompt.Confirm, "ask", staticmethod(must_not_ask))
    monkeypatch.setattr(vault, "main", fake_main)

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["--json", "vault"])
    assert excinfo.value.code == 0
    assert json.loads(capsys.readouterr().out)["output"] == "answer: False\n"


@pytest.mark.parametrize("flags", [[], ["--json"]])
def test_output_for_other_programs_is_not_hard_wrapped(flags, monkeypatch, capsys):
    from automation_tools.core.logger import console
    from automation_tools.tools import vault

    long_path = "/data/" + "x" * 200 + "/file.txt"
    monkeypatch.setattr(vault, "main", lambda: console.print(long_path))
    before = console.soft_wrap

    with pytest.raises(SystemExit):
        dispatch.main([*flags, "vault"])

    out = capsys.readouterr().out
    assert long_path in (json.loads(out)["output"] if flags else out)
    assert console.soft_wrap == before


def test_a_path_that_looks_like_markup_is_an_ordinary_error(capsys):
    # A literal, not built with pathlib: on Windows that would come out as
    # "[\\x].jpg", which is no closing tag and not what this is here to test.
    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["metadata", "[/x].jpg"])
    assert excinfo.value.code == 1
    assert "[/x].jpg" in capsys.readouterr().out
