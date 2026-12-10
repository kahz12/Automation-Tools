import os

import pytest

from automation_tools.tools import renamer


def test_build_pattern_regex():
    rx = renamer._build_pattern_regex("doc_{:03d}")
    assert rx is not None
    m = rx.match("doc_007")
    assert m and m.group(1) == "007"
    assert renamer._build_pattern_regex("no-placeholder") is None


def test_split_pattern_files():
    files = ["doc_001.txt", "doc_002.txt", "other.txt"]
    matching, pending, max_index = renamer._split_pattern_files(files, "doc_{:03d}")
    assert set(matching) == {"doc_001.txt", "doc_002.txt"}
    assert pending == ["other.txt"]
    assert max_index == 2


def test_generate_new_name_patron():
    assert renamer.generate_new_name("x.txt", ".", "patron", index=5, pattern="f_{:03d}") == "f_005.txt"


def test_generate_new_name_reemplazo():
    out = renamer.generate_new_name("foo_bar.txt", ".", "reemplazo", old_text="bar", new_text="baz")
    assert out == "foo_baz.txt"


def test_detect_dominant_pattern(tmp_path):
    for i in range(1, 4):
        (tmp_path / f"photo_{i:03d}.jpg").write_text("x")
    pattern, count, max_index = renamer.detect_dominant_pattern(str(tmp_path))
    assert pattern == "photo_{:03d}"
    assert count == 3
    assert max_index == 3


def test_auto_version_name(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert renamer._auto_version_name(str(tmp_path), "a.txt", set()) == "a_1.txt"
    assert renamer._auto_version_name(str(tmp_path), "b.txt", set()) == "b.txt"


def test_run_massive_rename_dry_run(tmp_path):
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text("x")
    renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{:03d}", apply_changes=False)
    # Dry-run leaves originals in place.
    assert (tmp_path / "a.txt").exists()
    assert not (tmp_path / "f_001.txt").exists()


def test_run_massive_rename_apply(tmp_path):
    for n in ("a.txt", "b.txt"):
        (tmp_path / n).write_text("x")
    renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{:03d}", apply_changes=True)
    names = set(os.listdir(tmp_path))
    assert {"f_001.txt", "f_002.txt"} <= names


@pytest.mark.parametrize("pattern", ["{x}", "{1}", "x_{", "{0.real.nope}", "{0[1]}", "{:s}"])
def test_a_bad_pattern_is_refused_before_anything_is_renamed(tmp_path, pattern):
    """Without the check, `{x}` and `{1}` would end in a KeyError/IndexError traceback."""
    (tmp_path / "a.txt").write_text("x")

    ok = renamer.run_massive_rename(str(tmp_path), mode="patron", pattern=pattern,
                                    apply_changes=True)

    assert ok is False
    assert sorted(os.listdir(tmp_path)) == ["a.txt"]


def test_replace_mode_without_the_text_to_find_is_an_error(tmp_path):
    (tmp_path / "a.txt").write_text("x")
    assert renamer.run_massive_rename(str(tmp_path), mode="reemplazo") is False


def test_replacing_spaces_works(tmp_path):
    (tmp_path / "a b.txt").write_text("x")
    renamer.run_massive_rename(str(tmp_path), mode="reemplazo", old_text=" ", new_text="_",
                               apply_changes=True)
    assert sorted(os.listdir(tmp_path)) == ["a_b.txt"]


def test_the_dry_run_hint_names_a_flag_that_exists(tmp_path, capsys):
    (tmp_path / "a.txt").write_text("x")
    renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{}")
    out = capsys.readouterr().out
    assert "--apply" in out
    assert "apply_changes" not in out


def _folder(tmp_path, names):
    """Files whose content is their own original name, to follow them around."""
    for name in names:
        (tmp_path / name).write_text(name)


def _contents(tmp_path):
    return {p.name: p.read_text() for p in tmp_path.iterdir()}


def test_restart_sequence_renumbers_from_one(tmp_path):
    """Files already in sequence must not push the new ones to trip_001_1.jpg."""
    _folder(tmp_path, ["IMG_a.jpg", "IMG_b.jpg", "trip_001.jpg", "trip_002.jpg"])

    assert renamer.run_massive_rename(
        str(tmp_path), mode="patron", pattern="trip_{:03d}",
        continue_sequence=False, apply_changes=True,
    ) is True

    assert _contents(tmp_path) == {
        "trip_001.jpg": "IMG_a.jpg",
        "trip_002.jpg": "IMG_b.jpg",
        "trip_003.jpg": "trip_001.jpg",
        "trip_004.jpg": "trip_002.jpg",
    }


def test_restart_sequence_dry_run_shows_the_real_plan(tmp_path, capsys):
    _folder(tmp_path, ["IMG_a.jpg", "trip_001.jpg"])

    renamer.run_massive_rename(
        str(tmp_path), mode="patron", pattern="trip_{:03d}", continue_sequence=False,
    )

    out = capsys.readouterr().out
    assert "'IMG_a.jpg' -> 'trip_001.jpg'" in out
    assert "_1.jpg" not in out


def test_a_cycle_of_renames_swaps_without_losing_a_file(tmp_path):
    _folder(tmp_path, ["a.txt", "b.txt"])

    assert renamer._apply_renames(str(tmp_path), [("a.txt", "b.txt"), ("b.txt", "a.txt")]) == 2

    assert _contents(tmp_path) == {"a.txt": "b.txt", "b.txt": "a.txt"}


def test_a_failed_rename_is_never_written_over(tmp_path, monkeypatch):
    """b.txt cannot move, so a.txt must not take its name."""
    _folder(tmp_path, ["a.txt", "b.txt"])
    real_rename = os.rename

    def rename(src, dst):
        if os.path.basename(src) == "b.txt":
            raise OSError("locked")
        real_rename(src, dst)

    monkeypatch.setattr(renamer.os, "rename", rename)

    applied = renamer._apply_renames(str(tmp_path), [("a.txt", "b.txt"), ("b.txt", "c.txt")])

    assert applied == 0
    assert _contents(tmp_path) == {"a.txt": "a.txt", "b.txt": "b.txt"}


# ── run_massive_rename: the early exits and the paths around the plan ────────
def _said(capsys):
    """Captured output with Rich's line wrapping undone."""
    return " ".join(capsys.readouterr().out.split())


def test_a_missing_directory_is_an_error(tmp_path, capsys):
    assert renamer.run_massive_rename(str(tmp_path / "nope"), mode="patron", pattern="f_{}") is False
    assert "does not exist" in _said(capsys)


def test_an_empty_directory_has_nothing_to_do(tmp_path, capsys):
    assert renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{}") is True
    assert "No files found" in _said(capsys)


def test_the_extension_filter_ignores_case_and_other_files(tmp_path):
    _folder(tmp_path, ["a.TXT", "b.jpg", "c.txt"])

    renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="n_{}",
                               ext_filter=".txt", apply_changes=True)

    assert _contents(tmp_path) == {"n_1.TXT": "a.TXT", "b.jpg": "b.jpg", "n_2.txt": "c.txt"}


def test_without_a_pattern_the_dominant_one_is_detected_and_continued(tmp_path, capsys):
    _folder(tmp_path, ["photo_001.jpg", "photo_002.jpg", "IMG_x.jpg"])

    assert renamer.run_massive_rename(str(tmp_path), mode="patron", apply_changes=True) is True

    assert "Auto-detected dominant pattern: photo_{:03d}" in _said(capsys)
    assert _contents(tmp_path)["photo_003.jpg"] == "IMG_x.jpg"


def test_without_a_pattern_or_a_dominant_one_it_asks_for_one(tmp_path, capsys):
    _folder(tmp_path, ["a.jpg", "b.jpg"])

    assert renamer.run_massive_rename(str(tmp_path), mode="patron", apply_changes=True) is False

    assert "Pattern is required" in _said(capsys)
    assert sorted(os.listdir(tmp_path)) == ["a.jpg", "b.jpg"]


def test_continuing_a_sequence_numbers_after_its_highest_index(tmp_path):
    _folder(tmp_path, ["trip_001.jpg", "trip_005.jpg", "IMG_a.jpg"])

    renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="trip_{:03d}",
                               continue_sequence=True, apply_changes=True)

    assert _contents(tmp_path) == {
        "trip_001.jpg": "trip_001.jpg", "trip_005.jpg": "trip_005.jpg", "trip_006.jpg": "IMG_a.jpg",
    }


def test_a_folder_already_in_sequence_is_left_alone(tmp_path, capsys):
    _folder(tmp_path, ["f_001.txt", "f_002.txt"])

    assert renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{:03d}",
                                      apply_changes=True) is True

    assert "every file already matches the pattern" in _said(capsys)
    assert sorted(os.listdir(tmp_path)) == ["f_001.txt", "f_002.txt"]


def test_a_conflict_without_auto_version_skips_the_file(tmp_path, capsys):
    _folder(tmp_path, ["a x.txt", "a_x.txt", "b x.txt"])

    renamer.run_massive_rename(str(tmp_path), mode="reemplazo", old_text=" ", new_text="_",
                               auto_version=False, apply_changes=True)

    assert "Conflict: 'a_x.txt' already exists" in _said(capsys)
    assert _contents(tmp_path) == {"a x.txt": "a x.txt", "a_x.txt": "a_x.txt", "b_x.txt": "b x.txt"}


def test_a_conflict_with_auto_version_gets_a_numbered_name(tmp_path):
    _folder(tmp_path, ["a x.txt", "a_x.txt"])

    renamer.run_massive_rename(str(tmp_path), mode="reemplazo", old_text=" ", new_text="_",
                               apply_changes=True)

    assert _contents(tmp_path) == {"a_x.txt": "a_x.txt", "a_x_1.txt": "a x.txt"}


def test_text_that_is_not_there_changes_nothing(tmp_path, capsys):
    _folder(tmp_path, ["a.txt"])

    assert renamer.run_massive_rename(str(tmp_path), mode="reemplazo", old_text="zzz",
                                      apply_changes=True) is True

    assert "No changes to apply" in _said(capsys)


@pytest.mark.parametrize("answer, expected", [
    (True, {"f_1.txt": "a.txt"}),
    (False, {"a.txt": "a.txt"}),
])
def test_preview_asks_before_renaming(tmp_path, monkeypatch, answer, expected):
    _folder(tmp_path, ["a.txt"])
    asked = []
    monkeypatch.setattr(renamer.prompt, "confirm",
                        lambda question, default=True: asked.append(question) or answer)

    assert renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{}",
                                      preview=True, apply_changes=True) is True

    assert asked == ["Apply these 1 renames?"]
    assert _contents(tmp_path) == expected


def test_preview_on_a_dry_run_asks_nothing(tmp_path, monkeypatch):
    _folder(tmp_path, ["a.txt"])
    monkeypatch.setattr(renamer.prompt, "confirm",
                        lambda *a, **k: pytest.fail("a dry run must not ask"))

    assert renamer.run_massive_rename(str(tmp_path), mode="patron", pattern="f_{}",
                                      preview=True) is True
    assert _contents(tmp_path) == {"a.txt": "a.txt"}
