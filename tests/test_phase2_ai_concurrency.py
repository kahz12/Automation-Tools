"""Phase 2 tests: expanded AI layer, bounded concurrency, streaming I/O, and module decomposition."""
from __future__ import annotations

import asyncio
from dataclasses import replace
import os
import tarfile
import threading
import time
from types import SimpleNamespace

from PIL import Image
import pytest
from textual.app import App
from textual.widgets import Label, Select

from automation_tools.ai import chunking, registry, retry
from automation_tools.ai.anthropic_api import AnthropicProvider
from automation_tools.ai.base import Capability, MissingKeyError
from automation_tools.ai.gemini import GeminiProvider
from automation_tools.ai.openai_compat import OpenAICompatProvider
from automation_tools.cli.screens import base as screens_base
from automation_tools.cli.screens import execution as screens_execution
from automation_tools.cli.screens import styles as screens_styles
from automation_tools.cli.screens.ai import SummarizerScreen
from automation_tools.core import cancel, parallel
from automation_tools.tools import (
    _flac_dsp,
    _pdf_readers,
    archiver,
    converter,
    duplicate_finder,
    flac_check,
    image_processor,
    ocr,
    pdf_builder,
    readme_generator,
    similar_images,
    summarizer,
    translator,
)


# ── AI Registry: local providers, AI_BASE_URL, AI_MODEL ──────────────────────
@pytest.fixture
def capture_build(monkeypatch):
    calls = []

    def fake_build(name, spec, api_key, model):
        calls.append({"name": name, "spec": spec, "api_key": api_key, "model": model})
        return SimpleNamespace(name=name, spec=spec, api_key=api_key, model=model)

    monkeypatch.setattr(registry, "_build", fake_build)
    return calls


@pytest.mark.parametrize("name,expected_port", [
    ("ollama", "11434"),
    ("lmstudio", "1234"),
])
def test_local_providers_do_not_require_api_key(name, expected_port, capture_build):
    registry.get_provider(Capability.TEXT, name=name)
    assert len(capture_build) == 1
    call = capture_build[0]
    assert call["name"] == name
    assert call["api_key"] == registry.LOCAL_PLACEHOLDER_KEY
    assert expected_port in (call["spec"].base_url or "")


def test_base_url_and_model_overrides(monkeypatch, capture_build):
    monkeypatch.setenv("AI_BASE_URL", "http://127.0.0.1:8080/v1")
    monkeypatch.setenv("AI_MODEL", "custom-env-model")

    # Local URL on openai allows keyless operation via env vars.
    registry.get_provider(Capability.TEXT, name="openai")
    assert capture_build[0]["spec"].base_url == "http://127.0.0.1:8080/v1"
    assert capture_build[0]["model"] == "custom-env-model"
    assert capture_build[0]["api_key"] == registry.LOCAL_PLACEHOLDER_KEY

    # Explicit args beat env vars.
    registry.get_provider(
        Capability.TEXT,
        name="openai",
        api_key="sk-explicit",
        model="explicit-model",
        base_url="https://proxy.example.com/v1",
    )
    assert capture_build[1]["spec"].base_url == "https://proxy.example.com/v1"
    assert capture_build[1]["model"] == "explicit-model"
    assert capture_build[1]["api_key"] == "sk-explicit"


def test_remote_custom_base_url_still_requires_key():
    with pytest.raises(MissingKeyError):
        registry.get_provider(
            Capability.TEXT, name="openai", base_url="https://proxy.example.com/v1"
        )


# ── AI Retry: HTTP status codes, Retry-After, jitter ─────────────────────────
class _HttpErr(Exception):
    def __init__(self, status_code: int, retry_after: str | None = None):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code
        headers = {"Retry-After": retry_after} if retry_after is not None else {}
        self.response = SimpleNamespace(status_code=status_code, headers=headers)


@pytest.mark.parametrize("code,expected", [
    (408, True),
    (429, True),
    (500, True),
    (502, True),
    (503, True),
    (504, True),
    (400, False),
    (401, False),
    (404, False),
])
def test_is_rate_limit_uses_structured_http_status(code, expected):
    assert retry.is_rate_limit(_HttpErr(code)) is expected


def test_is_rate_limit_retries_timeout_and_avoids_request_id_false_positive():
    assert retry.is_rate_limit(TimeoutError("socket read timed out")) is True
    assert retry.is_rate_limit(ConnectionResetError("peer reset")) is True
    assert retry.is_rate_limit(RuntimeError("bad request id=req429001")) is False


def test_with_retry_honours_retry_after_header_and_cap():
    attempts = 0
    slept = []

    def flaky():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise _HttpErr(429, retry_after="7.5")
        if attempts == 2:
            raise _HttpErr(503, retry_after="999")
        return "ok"

    res = retry.with_retry(flaky, label="Demo", sleep=slept.append)
    assert res == "ok"
    assert slept == [7.5, retry.MAX_RETRY_AFTER]


def test_with_retry_applies_jitter_when_requested(monkeypatch):
    monkeypatch.setattr(retry.random, "uniform", lambda a, b: b)
    attempts = 0
    slept = []

    def flaky():
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            raise _HttpErr(502)
        return "done"

    res = retry.with_retry(flaky, label="Demo", base_backoff=2.0, sleep=slept.append, jitter=0.25)
    assert res == "done"
    assert slept == [2.5]


# ── Adapters: streaming, truncation warnings, base_url ───────────────────────
def test_openai_compat_streaming_and_truncation_warning(monkeypatch):
    warnings = []
    monkeypatch.setattr("automation_tools.ai.openai_compat.print_warning", warnings.append)

    class _FakeCompletions:
        def create(self, **kwargs):
            assert kwargs.get("stream") is True
            return [
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="Hel"), finish_reason=None)]),
                SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content="lo"), finish_reason="length")]),
            ]

    fake_client = SimpleNamespace(chat=SimpleNamespace(completions=_FakeCompletions()))
    monkeypatch.setattr(OpenAICompatProvider, "_make_client", staticmethod(lambda key, url: fake_client))

    provider = OpenAICompatProvider("ollama", registry.PROVIDERS["ollama"], "local")
    seen = []
    out = provider.generate_text("hi", on_chunk=seen.append)
    assert out == "Hello"
    assert seen == ["Hel", "lo"]
    assert any("truncated" in w for w in warnings)


def test_anthropic_base_url_truncation_and_on_chunk(monkeypatch):
    warnings = []
    monkeypatch.setattr("automation_tools.ai.anthropic_api.print_warning", warnings.append)
    made_args = []

    fake_client = SimpleNamespace(
        messages=SimpleNamespace(
            create=lambda **kw: SimpleNamespace(
                content=[SimpleNamespace(type="text", text="partial")],
                usage=None,
                stop_reason="max_tokens",
            )
        )
    )

    def fake_make(api_key, base_url=None):
        made_args.append((api_key, base_url))
        return fake_client

    monkeypatch.setattr(AnthropicProvider, "_make_client", staticmethod(fake_make))
    spec = replace(registry.PROVIDERS["anthropic"], base_url="https://anthropic.proxy.local")
    provider = AnthropicProvider("anthropic", spec, "sk-ant")

    chunks = []
    assert provider.generate_text("hi", on_chunk=chunks.append) == "partial"
    assert made_args == [("sk-ant", "https://anthropic.proxy.local")]
    assert chunks == ["partial"]
    assert any("truncated" in w for w in warnings)


def test_gemini_truncation_warning_and_on_chunk(monkeypatch):
    warnings = []
    monkeypatch.setattr("automation_tools.ai.gemini.print_warning", warnings.append)

    fake_client = SimpleNamespace(
        models=SimpleNamespace(
            generate_content=lambda **kw: SimpleNamespace(
                text="cut off",
                usage_metadata=None,
                candidates=[SimpleNamespace(finish_reason="FinishReason.MAX_TOKENS")],
            )
        ),
        files=SimpleNamespace(),
    )
    monkeypatch.setattr(GeminiProvider, "_make_client", staticmethod(lambda key: fake_client))
    provider = GeminiProvider("gemini", registry.PROVIDERS["gemini"], "AIza-test")

    chunks = []
    assert provider.generate_text("hello", on_chunk=chunks.append) == "cut off"
    assert chunks == ["cut off"]
    assert any("truncated" in w for w in warnings)


# ── Chunking, fence stripping & secret redaction ─────────────────────────────
def test_strip_code_fence_variants():
    assert chunking.strip_code_fence("```markdown\n# Hi\n```") == "# Hi"
    assert chunking.strip_code_fence("```srt\n1\n00:00:01,000 --> 00:00:02,000\nHi\n```", languages=("srt",)) == (
        "1\n00:00:01,000 --> 00:00:02,000\nHi"
    )
    # Language mismatch preserves original text.
    assert chunking.strip_code_fence("```python\nprint(1)\n```", languages=("srt",)) == "```python\nprint(1)\n```"
    assert chunking.strip_code_fence("plain text") == "plain text"


def test_chunk_text_preserves_srt_cue_boundaries():
    cues = [
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},900\nLine {i} text here."
        for i in range(1, 7)
    ]
    srt = "\n\n".join(cues)
    parts = chunking.chunk_text(srt, max_chars=90, ext=".srt")
    assert len(parts) >= 2
    assert "".join(parts) == srt
    for part in parts:
        # Every cue inside a chunk has its timestamp intact alongside its dialogue.
        assert "-->" in part


def test_redact_secrets_masks_pem_tokens_and_assignments():
    sample = (
        "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA12345\n-----END RSA PRIVATE KEY-----\n"
        "token = sk-proj-abcdefghijklmnopqrstuvwx\n"
        "gh = ghp_1234567890abcdefghij1234567890\n"
        "PASSWORD=supersecretvalue123\n"
        "NORMAL_SETTING=hello\n"
    )
    clean = chunking.redact_secrets(sample)
    assert "MIIEowIBAAKCAQEA12345" not in clean
    assert "sk-proj-abcdefghijklmnopqrstuvwx" not in clean
    assert "ghp_1234567890abcdefghij1234567890" not in clean
    assert "supersecretvalue123" not in clean
    assert "[REDACTED_PRIVATE_KEY]" in clean
    assert "[REDACTED_TOKEN]" in clean
    assert "NORMAL_SETTING=hello" in clean


# ── core.parallel ────────────────────────────────────────────────────────────
def test_map_concurrent_preserves_order_and_reports_progress():
    def work(x: int) -> int:
        time.sleep(0.02 * (4 - x))
        return x * 10

    progress_events = []
    out = parallel.map_concurrent(
        [1, 2, 3, 4],
        work,
        workers=4,
        progress_callback=lambda cur, tot, msg: progress_events.append((cur, tot, msg)),
        label="Units",
    )
    assert out == [10, 20, 30, 40]
    assert len(progress_events) == 4
    assert progress_events[-1][:2] == (4.0, 4.0)
    assert "Units" in (progress_events[-1][2] or "")


def test_map_concurrent_propagates_cancel_contextvar():
    ev = threading.Event()

    def work(x: int) -> int:
        if x == 1:
            ev.set()
        cancel.check()
        time.sleep(0.05)
        cancel.check()
        return x

    with cancel.scope(ev):
        with pytest.raises(cancel.Cancelled):
            parallel.map_concurrent(list(range(20)), work, workers=4)


# ── Tool upgrades: concurrency, streaming & AI enhancements ──────────────────
def test_duplicate_finder_three_stage_pipeline_and_workers(tmp_path):
    # Same size (200 KiB), different head/tail -> quick hash separates without full hash.
    size = 200 * 1024
    (tmp_path / "a.bin").write_bytes(b"A" * size)
    (tmp_path / "b.bin").write_bytes(b"B" * size)
    # True duplicate pair.
    (tmp_path / "dup1.bin").write_bytes(b"Z" * size)
    (tmp_path / "dup2.bin").write_bytes(b"Z" * size)

    progress = []
    groups = duplicate_finder.find_duplicates(
        str(tmp_path),
        workers=2,
        progress_callback=lambda cur, tot, msg: progress.append((cur, tot)),
    )
    assert len(groups) == 1
    names = {os.path.basename(p) for p in next(iter(groups.values()))}
    assert names == {"dup1.bin", "dup2.bin"}
    assert progress


def test_similar_images_workers_and_progress(tmp_path):
    for name, color in (("red1.png", (220, 20, 20)), ("red2.png", (220, 20, 20)), ("blue.png", (20, 20, 220))):
        img = Image.new("RGB", (64, 64), color)
        img.save(tmp_path / name)

    progress = []
    images, unreadable = similar_images.scan_images(
        str(tmp_path),
        workers=2,
        progress_callback=lambda cur, tot, msg: progress.append((cur, tot)),
    )
    assert unreadable == 0
    assert len(images) == 3
    assert len(progress) == 3


def test_converter_and_image_processor_with_workers(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    for i in range(4):
        Image.new("RGB", (120, 80), (i * 50, 100, 150)).save(src / f"img_{i}.png")

    conv_progress = []
    assert converter.run_image_converter(
        str(src), "jpg", workers=2,
        progress_callback=lambda c, t, m: conv_progress.append((c, t)),
    ) is True
    assert len(list(src.glob("*.jpg"))) == 4
    assert len(conv_progress) == 4

    proc_out = tmp_path / "proc"
    proc_progress = []
    assert image_processor.run_batch_image_processor(
        str(src), operation="resize", output_dir=str(proc_out), max_size=60, workers=2,
        progress_callback=lambda c, t, m: proc_progress.append((c, t)),
    ) is True
    assert len(list(proc_out.glob("*.png"))) == 4
    assert len(proc_progress) == 8  # 4 png + 4 jpg in src


def test_ocr_downscales_oversized_image_and_strips_markdown_fence(tmp_path, monkeypatch):
    scans = tmp_path / "scans"
    scans.mkdir()
    huge = scans / "scan.png"
    Image.new("RGB", (3000, 1500), (240, 240, 240)).save(huge)

    captured = {}

    class _StubVision:
        name = "stub"

        def generate_vision(self, prompt, image_bytes, mime_type):
            captured["bytes"] = image_bytes
            captured["mime"] = mime_type
            return "```markdown\n# Extracted Title\n```"

    monkeypatch.setattr(ocr, "get_provider", lambda *a, **kw: _StubVision())

    out_dir = tmp_path / "out"
    progress = []
    assert ocr.run_ocr(
        str(scans),
        out_path=str(out_dir),
        markdown=True,
        workers=2,
        progress_callback=lambda c, t, m: progress.append((c, t)),
    ) is True

    # Uploaded image must be downscaled to <= MAX_IMAGE_SIDE.
    import io
    with Image.open(io.BytesIO(captured["bytes"])) as sent:
        assert max(sent.size) <= ocr.MAX_IMAGE_SIDE
    md_out = (out_dir / "scan.md").read_text(encoding="utf-8")
    assert md_out == "# Extracted Title"
    assert progress


def test_summarizer_recursive_reduce_and_workers(tmp_path, monkeypatch):
    monkeypatch.setattr(summarizer, "CHUNK_CHARS", 120)
    doc = tmp_path / "big.txt"
    doc.write_text("\n\n".join(f"Paragraph {i} " + ("word " * 15) for i in range(6)), encoding="utf-8")

    calls = []

    class _StubText:
        name = "stub"

        def generate_text(self, prompt, system=None):
            calls.append(prompt)
            # First-level chunk summaries are deliberately long (> CHUNK_CHARS)
            # so recursive reduce must trigger a group-reduction pass first.
            if prompt.startswith("Partial summaries (group "):
                return "GROUP SUMMARY"
            if prompt.startswith("Partial summaries:"):
                return "FINAL SUMMARY"
            return "S" * 60

    monkeypatch.setattr(summarizer, "get_provider", lambda *a, **kw: _StubText())
    out = tmp_path / "summary.md"
    progress = []
    assert summarizer.run_summarizer(
        str(doc),
        out_path=str(out),
        workers=2,
        progress_callback=lambda c, t, m: progress.append((c, t)),
    ) is True
    assert out.read_text(encoding="utf-8") == "FINAL SUMMARY"
    assert len(calls) >= 4
    assert progress


def test_translator_srt_chunking_with_workers(tmp_path, monkeypatch):
    monkeypatch.setattr(translator, "CHUNK_CHARS", 90)
    cues = [
        f"{i}\n00:00:{i:02d},000 --> 00:00:{i:02d},500\nHello number {i}."
        for i in range(1, 6)
    ]
    srt_file = tmp_path / "subs.srt"
    srt_file.write_text("\n\n".join(cues), encoding="utf-8")

    seen_chunks = []

    class _StubTranslator:
        name = "stub"

        def generate_text(self, prompt, system=None):
            seen_chunks.append(prompt)
            return prompt.replace("Hello", "Hola")

    monkeypatch.setattr(translator, "get_provider", lambda *a, **kw: _StubTranslator())
    out = tmp_path / "subs_es.srt"
    progress = []
    assert translator.run_translator(
        str(srt_file),
        target_lang="Spanish",
        out_path=str(out),
        workers=2,
        progress_callback=lambda c, t, m: progress.append((c, t)),
    ) is True
    assert len(seen_chunks) >= 2
    translated = out.read_text(encoding="utf-8")
    assert "Hola number 1." in translated
    assert "Hola number 5." in translated
    assert progress


def test_readme_generator_redacts_secrets_and_skips_sensitive_files(tmp_path):
    (tmp_path / ".env").write_text("OPENAI_API_KEY=sk-proj-supersecret1234567890", encoding="utf-8")
    (tmp_path / "id_rsa").write_text("secret", encoding="utf-8")
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo"\nAPI_KEY = "mysecretvalue9999"\n', encoding="utf-8"
    )
    tree = readme_generator.get_project_tree(str(tmp_path))
    assert ".env" not in tree
    assert "id_rsa" not in tree
    assert "pyproject.toml" in tree

    key_files = readme_generator.read_key_files(str(tmp_path))
    assert "mysecretvalue9999" not in key_files
    assert "[REDACTED]" in key_files


def test_pdf_builder_streaming_images_to_pdf(tmp_path):
    paths = []
    for i in range(3):
        p = tmp_path / f"p{i}.png"
        Image.new("RGB", (200, 150), (50 * i, 100, 200)).save(p)
        paths.append(str(p))

    out = tmp_path / "album.pdf"
    assert pdf_builder.images_to_pdf(paths, str(out)) is True
    from pypdf import PdfReader
    assert len(PdfReader(str(out)).pages) == 3


def test_archiver_streaming_tar_list_and_extract(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "hello.txt").write_text("world", encoding="utf-8")
    archive_path = tmp_path / "bundle.tar.gz"
    with tarfile.open(archive_path, "w:gz") as tf:
        tf.add(src / "hello.txt", arcname="hello.txt")

    entries = archiver.list_archive(str(archive_path))
    assert entries == [("hello.txt", 5)]
    dest = tmp_path / "extracted"
    extracted, skipped = archiver.extract_archive(str(archive_path), str(dest))
    assert extracted == ["hello.txt"]
    assert skipped == []
    assert (dest / "hello.txt").read_text(encoding="utf-8") == "world"


def test_flac_check_scan_accepts_workers_and_progress(tmp_path):
    for i in range(3):
        (tmp_path / f"bad_{i}.flac").write_bytes(b"not-a-flac")
    progress = []
    reports = flac_check.scan(
        str(tmp_path),
        ffmpeg=None,
        workers=2,
        progress_callback=lambda c, t, m: progress.append((c, t)),
    )
    assert len(reports) == 3
    assert all(r.status == flac_check.UNREADABLE for r in reports)
    assert len(progress) == 3


# ── Module decomposition re-exports & TUI local-provider label ───────────────
def test_decomposed_modules_preserve_all_reexports():
    assert screens_base._CSS is screens_styles._CSS
    assert screens_base._EXEC_CSS is screens_styles._EXEC_CSS
    assert screens_base._MODAL_CSS is screens_styles._MODAL_CSS
    assert screens_base.ExecutionScreen is screens_execution.ExecutionScreen
    assert screens_base.ConfirmModal is screens_execution.ConfirmModal
    assert screens_base._ConsoleSink is screens_execution._ConsoleSink
    assert screens_base.tui_confirm is screens_execution.tui_confirm
    assert screens_base._CURRENT_EXECUTOR is screens_execution._CURRENT_EXECUTOR

    assert pdf_builder.Block is _pdf_readers.Block
    assert pdf_builder.read_docx is _pdf_readers.read_docx
    assert pdf_builder.read_odt is _pdf_readers.read_odt
    assert pdf_builder.read_pptx is _pdf_readers.read_pptx
    assert pdf_builder.extract_blocks is _pdf_readers.extract_blocks
    assert pdf_builder.OFFICE_EXTS is _pdf_readers.OFFICE_EXTS

    assert flac_check.StreamInfo is _flac_dsp.StreamInfo
    assert flac_check.FlacReport is _flac_dsp.FlacReport
    assert flac_check.read_streaminfo is _flac_dsp.read_streaminfo
    assert flac_check.find_cutoff is _flac_dsp.find_cutoff
    assert flac_check._decide is _flac_dsp._decide
    assert flac_check.AUTHENTIC == _flac_dsp.AUTHENTIC


def test_tui_provider_mixin_marks_local_provider_key_as_optional():
    class _App(App):
        def on_mount(self) -> None:
            self.push_screen(SummarizerScreen())

    async def go():
        app = _App()
        async with app.run_test() as pilot:
            await pilot.pause()
            screen = app.screen
            screen.query_one("#provider", Select).value = "ollama"
            await pilot.pause()
            return str(screen.query_one("#api-key-label", Label).render())

    label = asyncio.run(go())
    assert "optional" in label.lower()
    assert "OLLAMA_API_KEY" in label
