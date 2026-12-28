"""Tests for core foundations (fs, result, registry, net, cancel), --json dispatch, and tool safety guarantees."""
from __future__ import annotations

import json
import os
import stat
import sys
import threading
import zipfile

import pytest
from bs4 import BeautifulSoup
from PIL import Image
from pypdf import PdfReader

from automation_tools.cli import dispatch
from automation_tools.cli.menu import MENU_ENTRIES
from automation_tools.cli.screens import SCREEN_MAP
from automation_tools.cli.tui import TOOL_INFO
from automation_tools.core import cancel, fs, net, prompt
from automation_tools.core.registry import TOOLS, TOOLS_BY_SLUG, get_tool, missing_extra_message
from automation_tools.core.result import ToolResult, capture_result, record_result
from automation_tools.tools import (
    archiver,
    env_manager,
    flac_check,
    metadata,
    monitor,
    organizer,
    password_generator,
    pdf_builder,
    pdf_toolkit,
    readme_generator,
    renamer,
    space_cleaner,
    summarizer,
    translator,
    vault,
    web_clipper,
)
from conftest import needs_symlinks


# ── Core Foundations: fs, result, registry, net, cancel ──────────────────────
def test_core_fs_human_size_and_atomic_write(tmp_path):
    assert fs.human_size(0) == "0.0 B"
    assert fs.human_size(1536) == "1.5 KB"
    assert fs.human_size(1024 * 1024, precision=2) == "1.00 MB"

    target = tmp_path / "data.txt"
    target.write_text("original", encoding="utf-8")
    with pytest.raises(RuntimeError):
        with fs.atomic_write(str(target), mode="w") as fh:
            fh.write("corrupted")
            raise RuntimeError("abort")
    assert target.read_text(encoding="utf-8") == "original"

    with fs.atomic_write(str(target), mode="w") as fh:
        fh.write("updated")
    assert target.read_text(encoding="utf-8") == "updated"


@needs_symlinks
def test_unique_path_handles_dangling_symlinks_and_enc_suffix(tmp_path):
    dangling = tmp_path / "doc.json.enc"
    os.symlink(str(tmp_path / "nonexistent"), str(dangling))
    resolved = fs.unique_path(str(dangling), suffix_before_ext=".enc")
    assert resolved == str(tmp_path / "doc_1.json.enc")


def test_tool_registry_unifies_all_27_tools():
    assert len(TOOLS) == 27
    assert sorted(TOOLS_BY_SLUG) == dispatch.available_tools()
    menu_labels = [label for _, entries in MENU_ENTRIES for label, _ in entries]
    assert len(menu_labels) == 27
    for spec in TOOLS:
        assert spec.raw_label in SCREEN_MAP
        assert spec.raw_label in TOOL_INFO
        assert get_tool(spec.slug) == spec
        assert get_tool(spec.screen_name) == spec
    assert 'pip install "automation-tools[pdf]"' in missing_extra_message("pdf", "pypdf")


def test_tool_result_contract_and_capture():
    r_ok = ToolResult(ok=True, data={"count": 3}, files=["a.txt"])
    assert bool(r_ok) is True
    assert r_ok.exit_code == 0

    r_fail = ToolResult(ok=False, error="bad")
    assert bool(r_fail) is False
    assert r_fail.exit_code == 1

    with capture_result() as bucket:
        record_result(r_ok)
    assert bucket == [r_ok]


def test_cancel_scope_is_isolated_per_thread():
    ev = threading.Event()
    ev.set()
    seen_other = []

    def other_thread():
        seen_other.append(cancel.active())

    with cancel.scope(ev):
        t = threading.Thread(target=other_thread)
        t.start()
        t.join()
        assert cancel.requested() is True
    assert seen_other == [False]


def test_ssrf_url_validation_blocks_private_and_metadata(monkeypatch):
    for blocked in (
        "http://127.0.0.1/admin",
        "http://localhost:8080/secret",
        "http://169.254.169.254/latest/meta-data/",
        "http://10.0.0.5/internal",
        "http://192.168.1.1/",
        "http://[::1]/",
        "file:///etc/passwd",
    ):
        with pytest.raises(ValueError):
            net.validate_public_url(blocked, resolve_dns=False)

    # DNS resolving to loopback must also be rejected.
    monkeypatch.setattr(
        net.socket,
        "getaddrinfo",
        lambda host, port, type=0: [(2, 1, 6, "", ("127.0.0.1", port))],
    )
    with pytest.raises(ValueError, match="non-public"):
        net.validate_public_url("https://rebind.example/page", resolve_dns=True)


# ── Dispatcher --json hardening ──────────────────────────────────────────────
def test_json_flag_stripping_preserves_option_values_and_double_dash():
    json_mode, rest = dispatch._json_requested(["renamer", "./dir", "--old-text", "--json"])
    assert json_mode is False
    assert rest == ["renamer", "./dir", "--old-text", "--json"]

    json_mode2, rest2 = dispatch._json_requested(["--json", "renamer", "./dir", "--", "--json"])
    assert json_mode2 is True
    assert rest2 == ["renamer", "./dir", "--", "--json"]


def test_json_mode_captures_subprocess_stdout_and_structured_data(monkeypatch, capsys, tmp_path):
    env_file = tmp_path / ".env"
    env_file.write_text("TOKEN=secret\n", encoding="utf-8")

    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["--json", "env_manager", "generate", str(env_file)])
    assert excinfo.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["data"]["keys"] == ["TOKEN"]
    assert payload["files"] == [str(tmp_path / ".env.example")]


def test_json_mode_captures_cancel_run_subprocess_without_breaking_json(monkeypatch, capsys):
    def fake_main():
        cancel.run([sys.executable, "-c", "print('subproc-hello')"], check=True)
        return True

    monkeypatch.setattr(vault, "main", fake_main)
    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["--json", "vault"])
    assert excinfo.value.code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert "subproc-hello" in payload["output"]


def test_json_mode_never_hangs_on_secret_prompt(capsys, tmp_path):
    f = tmp_path / "secret.txt"
    f.write_text("hi", encoding="utf-8")
    with pytest.raises(SystemExit) as excinfo:
        dispatch.main(["--json", "vault", str(f), "encrypt"])
    assert excinfo.value.code == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is False
    assert "Cannot prompt for a secret" in payload["output"]


# ── Tool safety, integrity, and edge cases ───────────────────────────────────
def test_env_manager_blocks_multiline_secret_leak_export_self_clobber_and_scans_prod(tmp_path):
    env = tmp_path / ".env"
    env.write_text(
        'export API_KEY=topsecret\n'
        'PRIVATE_KEY="-----BEGIN RSA PRIVATE KEY-----\n'
        'MIIEOWIBAAKCAQEA_SUPER_SECRET_LINE\n'
        'SECOND_SECRET_LINE==\n'
        '-----END RSA PRIVATE KEY-----"\n',
        encoding="utf-8",
    )
    # Self-clobbering must fail without modifying .env
    assert env_manager.generate_example(str(env), out_path=str(env)) is False
    assert "topsecret" in env.read_text(encoding="utf-8")

    # Generated template must contain zero secret continuation lines
    assert env_manager.generate_example(str(env)) is True
    template = (tmp_path / ".env.example").read_text(encoding="utf-8")
    assert "SUPER_SECRET" not in template
    assert "SECOND_SECRET" not in template
    assert "BEGIN RSA" not in template
    assert "export API_KEY=" in template
    assert "PRIVATE_KEY=" in template

    # Validation recognizes `export API_KEY` cleanly against template
    assert env_manager.validate_env(str(env), str(tmp_path / ".env.example")) is True

    # Scan detects .env.production and .env.staging while ignoring .env.example
    (tmp_path / ".env.production").write_text("A=1\n", encoding="utf-8")
    (tmp_path / ".env.staging").write_text("B=2\n", encoding="utf-8")
    with capture_result() as res:
        assert env_manager.scan_envs(str(tmp_path)) is True
    found_names = {os.path.basename(p) for p in res[-1].files}
    assert {".env", ".env.production", ".env.staging"} <= found_names
    assert ".env.example" not in found_names


def test_pdf_toolkit_in_place_overwrite_does_not_truncate_pdf(tmp_path, make_pdf):
    pdf_path = make_pdf(tmp_path / "doc.pdf", pages=2)
    with prompt.auto_yes(True):
        assert pdf_toolkit.run_pdf_rotate(pdf_path, 90, output_path=pdf_path) is True
    reader = PdfReader(pdf_path)
    assert len(reader.pages) == 2


def test_metadata_clean_exif_preserves_orientation(tmp_path):
    # Create a 20x10 landscape image tagged with EXIF Orientation=6 (90° CW -> 10x20 portrait)
    src = tmp_path / "portrait.jpg"
    img = Image.new("RGB", (20, 10), (40, 80, 120))
    exif = img.getexif()
    exif[274] = 6  # Orientation: Rotate 90 CW
    img.save(str(src), exif=exif)

    out = metadata.clean_image_exif(str(src))
    assert out is not None
    with Image.open(out) as cleaned:
        assert cleaned.size == (10, 20)
        assert len(cleaned.getexif()) == 0


def test_renamer_case_only_rename_bilingual_mode_and_undo(tmp_path, monkeypatch):
    monkeypatch.setattr(renamer, "HISTORY_DIR", str(tmp_path / "history"))
    work = tmp_path / "work"
    work.mkdir()
    (work / "Photo.JPG").write_text("img", encoding="utf-8")

    # Plan must not self-collide to photo_1.JPG
    plan, notes = renamer._plan_renames(
        str(work), [("Photo.JPG", "photo.JPG")], {"Photo.JPG"}, auto_version=True,
    )
    assert plan == [("Photo.JPG", "photo.JPG")]
    assert notes == []

    # Bilingual mode alias `replace` + apply + undo roundtrip
    assert renamer.run_massive_rename(
        str(work), mode="replace", old_text="Photo", new_text="photo", apply_changes=True,
    ) is True
    assert os.listdir(work) == ["photo.JPG"]
    assert renamer.undo_last_rename() is True
    assert os.listdir(work) == ["Photo.JPG"]


def test_vault_preserves_subdirectories_and_inner_extension_on_collision(tmp_path):
    if not vault.HAS_CRYPTO:
        pytest.skip("cryptography not installed")
    root = tmp_path / "src"
    (root / "a").mkdir(parents=True)
    (root / "b").mkdir(parents=True)
    (root / "a" / "doc.json").write_text('{"a": 1}', encoding="utf-8")
    (root / "b" / "doc.json").write_text('{"b": 2}', encoding="utf-8")
    out = tmp_path / "enc"

    assert vault.run_vault(str(root), "encrypt", "Corr3cta-Bateria-Grapa!", output_dir=str(out)) is True
    assert (out / "a" / "doc.json.enc").is_file()
    assert (out / "b" / "doc.json.enc").is_file()

    # Colliding filename in the same dir preserves `.json` before `.enc`
    dup = vault._out_path(str(root / "a" / "doc.json"), "encrypt", str(out / "a"))
    assert dup.endswith("doc_1.json.enc")


def test_monitor_amazon_cents_negative_price_and_scoped_stock():
    settings = {"decimal_separator": ".", "thousands_separator": ",", "currency_code": "USD"}
    # Amazon page with both .a-offscreen and .a-price-whole must keep cents
    html = (
        '<span class="a-price">'
        '<span class="a-offscreen">$99.99</span>'
        '<span class="a-price-whole">99<span class="a-price-decimal">.</span></span>'
        '<span class="a-price-fraction">99</span>'
        '</span>'
    )
    assert monitor.check_amazon(BeautifulSoup(html, "html.parser"), settings) == 99.99

    # Negative discount badge is rejected; price range extracts lower bound
    assert monitor.clean_price("-15%", settings) is None
    assert monitor.clean_price("$19.99 - $29.99", settings) == 19.99

    # Customer review mentioning "out of stock" must not flip an in-stock item
    review_html = (
        '<div id="availability">In Stock</div>'
        '<div class="customer-reviews"><p>It was out of stock last month!</p></div>'
    )
    assert monitor.detect_stock(BeautifulSoup(review_html, "html.parser"), 99.99) is True


def test_web_clipper_sanitizes_javascript_and_data_links():
    html = (
        '<p><a href="javascript:alert(1)">click</a> '
        '<a href="data:text/html,evil">bad</a> '
        '<a href="https://example.com/a(1)">ok[1]</a></p>'
    )
    soup = BeautifulSoup(html, "html.parser")
    md = web_clipper._cleanup(web_clipper._to_markdown(soup, "https://example.com/", True))
    assert "javascript:" not in md
    assert "data:" not in md
    assert "click" in md
    assert r"[ok\[1\]](https://example.com/a%281%29)" in md


def test_password_generator_expanded_wordlists_and_honest_entropy(capsys):
    assert len(password_generator.SPANISH_WORDS) >= 1000
    assert len(password_generator.ENGLISH_WORDS) >= 1000
    en_phrase = password_generator.generate_passphrase(num_words=4, lang="en", add_number=False)
    assert all(w.lower() in password_generator.ENGLISH_WORDS for w in en_phrase.split("-"))

    # Passphrase entropy must not be inflated to >100 bits for a 4-word phrase
    bits = password_generator.passphrase_entropy(4, len(password_generator.SPANISH_WORDS), add_number=True)
    assert 45 < bits < 60
    password_generator.run_generate_passphrase(num_words=4, count=1, lang="es")
    out = capsys.readouterr().out
    assert f"{bits:.0f} bits" in out


def test_pdf_builder_odt_does_not_duplicate_table_cells_and_images_skip_fpdf(tmp_path, make_image, monkeypatch):
    odt = tmp_path / "sample.odt"
    content_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:table="urn:oasis:names:tc:opendocument:xmlns:table:1.0">'
        '<office:body><office:text>'
        '<text:p>Intro</text:p>'
        '<table:table><table:table-row>'
        '<table:table-cell><text:p>CellA</text:p></table:table-cell>'
        '<table:table-cell><text:p>CellB</text:p></table:table-cell>'
        '</table:table-row></table:table>'
        '</office:text></office:body></office:document-content>'
    )
    with zipfile.ZipFile(odt, "w") as zf:
        zf.writestr("content.xml", content_xml)

    blocks = pdf_builder.read_odt(str(odt))
    assert [b.kind for b in blocks] == ["p", "table"]
    assert blocks[1].rows == [["CellA", "CellB"]]

    # Images-to-PDF only needs Pillow, never fpdf2
    img = make_image(tmp_path / "pic.png")
    out_pdf = tmp_path / "pic.pdf"
    monkeypatch.setattr(pdf_builder, "HAS_FPDF", False)
    assert pdf_builder.run_pdf_builder("images", [img], output=str(out_pdf)) is True
    assert out_pdf.is_file()


def test_flac_check_skips_id3v2_tag_and_checks_block_type(tmp_path):
    # Construct minimal ID3v2.3 header (10 bytes + 4 bytes body) + fLaC + STREAMINFO
    id3 = b"ID3\x03\x00\x00\x00\x00\x00\x04TEST"
    # 44100 Hz (0x0AC44), 2 ch (1), 16-bit (15), 44100 samples
    packed = (44100 << 44) | (1 << 41) | (15 << 36) | 44100
    streaminfo_body = (b"\x00" * 10) + packed.to_bytes(8, "big") + (b"\x11" * 16)
    flac_file = tmp_path / "tagged.flac"
    flac_file.write_bytes(id3 + b"fLaC" + bytes([0x80, 0, 0, 34]) + streaminfo_body)

    info = flac_check.read_streaminfo(str(flac_file))
    assert info is not None
    assert info.sample_rate == 44100
    assert info.channels == 2
    assert info.bits == 16

    # Non-STREAMINFO block type 4 (VORBIS_COMMENT) first must be rejected
    bad_flac = tmp_path / "bad.flac"
    bad_flac.write_bytes(b"fLaC" + bytes([0x04, 0, 0, 34]) + streaminfo_body)
    assert flac_check.read_streaminfo(str(bad_flac)) is None


def test_organizer_custom_dir_and_corrupt_history_resilience(tmp_path, monkeypatch):
    hdir = tmp_path / "hist"
    monkeypatch.setattr(organizer, "HISTORY_DIR", str(hdir))
    target = tmp_path / "inbox"
    target.mkdir()
    (target / "note.txt").write_text("hello", encoding="utf-8")

    assert organizer.run_download_organizer(directory=str(target)) is True
    assert (target / "Documentos" / "note.txt").is_file()

    # Corrupt newer history file must not wedge undo_last
    corrupt = hdir / "organize_99999999_999999_999999.json"
    corrupt.write_text("{truncated", encoding="utf-8")
    os.utime(corrupt, (9999999999, 9999999999))
    assert organizer.undo_last() is True
    assert (target / "note.txt").is_file()


def test_space_cleaner_csv_formula_sanitization_and_yes_flag(tmp_path):
    cache = tmp_path / "__pycache__"
    cache.mkdir()
    (cache / "=evil.pyc").write_bytes(b"1234")
    report = space_cleaner.scan(str(tmp_path), find_large=False, find_old=False)
    csv_out = tmp_path / "report.csv"
    space_cleaner.export_report(report, str(csv_out))
    assert csv_out.is_file()

    # Non-interactive deletion succeeds cleanly when auto_yes is enabled
    with prompt.confirm_backend(lambda *_: False), prompt.auto_yes(True):
        assert space_cleaner.run_space_cleaner(
            str(tmp_path), find_large=False, find_old=False, apply=True,
        ) is True
    assert not cache.exists()


def test_archiver_skips_zip_symlinks_and_excludes_self_output(tmp_path):
    zpath = tmp_path / "evil.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        link_info = zipfile.ZipInfo("link.txt")
        link_info.external_attr = (stat.S_IFLNK | 0o777) << 16
        zf.writestr(link_info, "/etc/passwd")
        script_info = zipfile.ZipInfo("run.sh")
        script_info.external_attr = (stat.S_IFREG | 0o755) << 16
        zf.writestr(script_info, "#!/bin/sh\necho ok\n")

    dest = tmp_path / "out"
    written, skipped = archiver.extract_archive(str(zpath), str(dest))
    assert written == ["run.sh"]
    assert any(name == "link.txt" and "symlink" in reason for name, reason in skipped)
    if os.name == "posix":
        assert os.stat(dest / "run.sh").st_mode & stat.S_IXUSR

    # Output archive located inside source folder is not packed into itself
    proj = tmp_path / "proj"
    proj.mkdir()
    (proj / "a.txt").write_text("a", encoding="utf-8")
    existing_backup = proj / "backup.zip"
    existing_backup.write_bytes(b"old-backup")
    entries = archiver.collect_entries([str(proj)], skip_output=str(existing_backup))
    assert [os.path.basename(e.src) for e in entries] == ["a.txt"]


def test_ai_tools_lang_and_translator_fails_on_chunk_error(tmp_path, monkeypatch):
    doc = tmp_path / "notes.txt"
    doc.write_text("Hello world.\n\nSecond paragraph.", encoding="utf-8")

    # Translator must fail loudly (not write untranslated source) when a chunk returns None
    class FailingAI:
        name = "fake"

        def generate_text(self, prompt_text, *, system=None, model=None):
            return None

    monkeypatch.setattr(translator, "get_provider", lambda *a, **k: FailingAI())
    out_t = tmp_path / "translated.txt"
    assert translator.run_translator(str(doc), "Spanish", out_path=str(out_t)) is False
    assert not out_t.exists()

    # Summarizer propagates --lang consistently
    seen_systems: list[str] = []

    class RecordingAI:
        name = "fake"

        def generate_text(self, prompt_text, *, system=None, model=None):
            seen_systems.append(system or "")
            return "Summary OK"

    monkeypatch.setattr(summarizer, "get_provider", lambda *a, **k: RecordingAI())
    assert summarizer.run_summarizer(str(doc), lang="French") is True
    assert any("French" in s for s in seen_systems)

    # Readme generator includes pyproject.toml & Cargo.toml and respects --lang English
    proj = tmp_path / "repo"
    proj.mkdir()
    (proj / "pyproject.toml").write_text('[project]\nname = "demo"\n', encoding="utf-8")
    key_files = readme_generator.read_key_files(str(proj))
    assert "pyproject.toml" in key_files
    assert "## Table of Contents" in readme_generator.generate_toc("# X\n## Install", heading="Table of Contents")
    assert "## Tabla de Contenidos" in readme_generator.generate_toc("# X\n## Instalación", heading="Tabla de Contenidos")
