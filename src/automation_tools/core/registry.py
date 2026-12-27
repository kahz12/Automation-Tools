"""Single source of truth for all 27 tools in Automation-Tools.

Replaces the four separate catalogues previously scattered across ``dispatch.py``,
``menu.py``, ``tui.py``, and ``cli/screens/__init__.py``. Links every CLI slug
to its menu category, display label, TUI screen class, bilingual search
keywords, and optional pip extra.
"""
from __future__ import annotations

from dataclasses import dataclass
import importlib.util
from typing import Dict, List, Optional, Tuple


def _module_available(module_name: str) -> bool:
    """Checks whether ``module_name`` can be imported without actually importing it."""
    try:
        return importlib.util.find_spec(module_name) is not None
    except (ImportError, ModuleNotFoundError, ValueError):
        return False


def missing_extra_message(extra: str, package: Optional[str] = None) -> str:
    """Uniform user-facing hint when an optional dependency extra is absent."""
    what = f"'{package}'" if package else f"the [{extra}] extra"
    return (
        f"Missing optional dependency ({what}). "
        f'Install it with: pip install "automation-tools[{extra}]"'
    )


@dataclass(frozen=True, slots=True)
class ToolSpec:
    """Metadata describing one tool across CLI, TUI, packaging, and search."""

    slug: str
    category: str
    raw_label: str
    icon: str
    title: str
    description: str
    screen_name: str
    extra: Optional[str] = None
    required_modules: Tuple[str, ...] = ()
    any_of_modules: Tuple[str, ...] = ()
    keywords: Tuple[str, ...] = ()

    def is_available(self) -> bool:
        """True when all required optional dependencies for this tool exist."""
        if self.required_modules and not all(_module_available(m) for m in self.required_modules):
            return False
        if self.any_of_modules and not any(_module_available(m) for m in self.any_of_modules):
            return False
        return True

    def install_hint(self) -> Optional[str]:
        """Suggested pip command if this tool's optional extra is missing."""
        if not self.extra or self.is_available():
            return None
        return f'pip install "automation-tools[{self.extra}]"'


TOOLS: Tuple[ToolSpec, ...] = (
    # ── Files ────────────────────────────────────────────────────────────────
    ToolSpec(
        slug="renamer",
        category="📂  Files",
        raw_label="✂️   Massive Renamer",
        icon="✂️",
        title="Massive Renamer",
        description="Rename batches of files using patterns,\ndates, or text replacement.",
        screen_name="RenamerScreen",
        keywords=("renombrar", "rename", "patron", "pattern", "batch"),
    ),
    ToolSpec(
        slug="organizer",
        category="📂  Files",
        raw_label="📦  Organize Downloads",
        icon="📦",
        title="Organize Downloads",
        description="Move files in Downloads into subfolders\nby type. Supports undo and history.",
        screen_name="OrganizerScreen",
        keywords=("descargas", "downloads", "organizar", "sort", "undo"),
    ),
    ToolSpec(
        slug="duplicate_finder",
        category="📂  Files",
        raw_label="🧬  Duplicate Detector",
        icon="🧬",
        title="Duplicate Detector",
        description="Find identical files by content (MD5).\nOptional CSV export and auto-delete.",
        screen_name="DuplicatesScreen",
        keywords=("duplicados", "duplicates", "md5", "hash"),
    ),
    ToolSpec(
        slug="similar_images",
        category="📂  Files",
        raw_label="👯  Similar Photos",
        icon="👯",
        title="Similar Photos",
        description="Group photos that look alike even if the\nfiles differ. Resized, re-sent, re-saved.",
        screen_name="SimilarImagesScreen",
        extra="images",
        required_modules=("PIL",),
        keywords=("fotos", "similares", "dhash", "images", "perceptual"),
    ),
    ToolSpec(
        slug="space_cleaner",
        category="📂  Files",
        raw_label="🧹  Space Cleaner",
        icon="🧹",
        title="Space Cleaner",
        description="Detect cache, large, and old files.\nDry-run by default — safe to explore.",
        screen_name="CleanerScreen",
        keywords=("limpiar", "espacio", "disk", "cache", "junk"),
    ),
    ToolSpec(
        slug="archiver",
        category="📂  Files",
        raw_label="💾  Archiver",
        icon="💾",
        title="Archiver",
        description="Bundle files into a zip/tar backup, list\nit, or extract it. Dry-run by default.",
        screen_name="ArchiverScreen",
        keywords=("zip", "tar", "backup", "comprimir", "extraer"),
    ),
    ToolSpec(
        slug="log_analyzer",
        category="📂  Files",
        raw_label="🔍  Log Analyzer",
        icon="🔍",
        title="Log Analyzer",
        description="Scan .log files for keywords or regex\npatterns. Exports a full report.",
        screen_name="LogAnalyzerScreen",
        keywords=("logs", "grep", "regex", "errors"),
    ),
    # ── Conversion ───────────────────────────────────────────────────────────
    ToolSpec(
        slug="converter",
        category="🔄  Conversion",
        raw_label="🖼️   Image Converter",
        icon="🖼️",
        title="Image Converter",
        description="Convert images between formats\n(png, jpg, webp…) or render PDF to images.",
        screen_name="ConverterScreen",
        extra="images",
        required_modules=("PIL",),
        keywords=("convertir", "webp", "png", "jpg", "pdf2image"),
    ),
    ToolSpec(
        slug="image_processor",
        category="🔄  Conversion",
        raw_label="🪄  Image Processor",
        icon="🪄",
        title="Image Processor",
        description="Batch resize, compress or watermark\nimages. Originals are never touched.",
        screen_name="ImageProcessorScreen",
        extra="images",
        required_modules=("PIL",),
        keywords=("resize", "compress", "watermark", "marca", "imagenes"),
    ),
    ToolSpec(
        slug="pdf_builder",
        category="🔄  Conversion",
        raw_label="📄  Convert to PDF",
        icon="📄",
        title="Convert to PDF",
        description="Documents, images or a mixed batch into\nPDF. No external binaries needed.",
        screen_name="PdfConverterScreen",
        extra="pdf",
        any_of_modules=("fpdf", "PIL", "pypdf"),
        keywords=("docx", "odt", "pptx", "markdown", "pdf"),
    ),
    ToolSpec(
        slug="pdf_toolkit",
        category="🔄  Conversion",
        raw_label="📑  PDF Toolkit",
        icon="📑",
        title="PDF Toolkit",
        description="Merge, split, extract, rotate, encrypt\nor decrypt PDF files. No extra deps.",
        screen_name="PdfToolkitScreen",
        extra="pdf",
        required_modules=("pypdf",),
        keywords=("merge", "split", "rotate", "unir", "dividir", "pdf"),
    ),
    # ── AI ───────────────────────────────────────────────────────────────────
    ToolSpec(
        slug="summarizer",
        category="🧠  AI",
        raw_label="📝  Document Summarizer",
        icon="📝",
        title="Document Summarizer",
        description="Generate an executive summary of PDF\nor TXT files using the AI provider you pick.",
        screen_name="SummarizerScreen",
        extra="ai",
        any_of_modules=("google.genai", "openai", "anthropic"),
        keywords=("resumen", "resumir", "summary", "llm", "ai"),
    ),
    ToolSpec(
        slug="translator",
        category="🧠  AI",
        raw_label="🌐  File Translator",
        icon="🌐",
        title="File Translator",
        description="Translate text, subtitles, or code files\nto any language via your AI provider.",
        screen_name="TranslatorScreen",
        extra="ai",
        any_of_modules=("google.genai", "openai", "anthropic"),
        keywords=("traducir", "traduccion", "srt", "translate", "ai"),
    ),
    ToolSpec(
        slug="readme_generator",
        category="🧠  AI",
        raw_label="📘  README Generator",
        icon="📘",
        title="README Generator",
        description="Analyze a project directory and auto-generate\na professional README with AI.",
        screen_name="ReadmeScreen",
        extra="ai",
        any_of_modules=("google.genai", "openai", "anthropic"),
        keywords=("readme", "docs", "markdown", "ai"),
    ),
    ToolSpec(
        slug="ocr",
        category="🧠  AI",
        raw_label="🔡  Image OCR",
        icon="🔡",
        title="Image OCR",
        description="Extract text from images or scans with AI\nvision. Plain text or Markdown.",
        screen_name="OcrScreen",
        extra="ai",
        any_of_modules=("google.genai", "openai", "anthropic"),
        keywords=("ocr", "texto", "vision", "scan", "ai"),
    ),
    ToolSpec(
        slug="transcriber",
        category="🧠  AI",
        raw_label="🎤  A/V Transcriber",
        icon="🎤",
        title="A/V Transcriber",
        description="Transcribe audio or video into SRT\nsubtitles or plain text with AI.",
        screen_name="TranscriberScreen",
        extra="ai",
        any_of_modules=("google.genai", "openai", "anthropic"),
        keywords=("audio", "video", "subtitulos", "whisper", "transcribir", "ai"),
    ),
    # ── Web & Multimedia ─────────────────────────────────────────────────────
    ToolSpec(
        slug="monitor",
        category="🌐  Web & Multimedia",
        raw_label="💰  Price Monitor",
        icon="💰",
        title="Price Monitor",
        description="Track product prices on MercadoLibre\nand Amazon. Supports Telegram alerts.",
        screen_name="MonitorScreen",
        extra="web",
        required_modules=("requests", "bs4"),
        keywords=("precios", "amazon", "mercadolibre", "telegram", "alerts"),
    ),
    ToolSpec(
        slug="youtube_downloader",
        category="🌐  Web & Multimedia",
        raw_label="📺  YouTube Downloader",
        icon="📺",
        title="YouTube Downloader",
        description="Download videos (MP4) or audio (MP3)\nfrom YouTube. Playlist support.",
        screen_name="YoutubeScreen",
        extra="media",
        required_modules=("yt_dlp",),
        keywords=("youtube", "mp3", "mp4", "yt-dlp", "descargar"),
    ),
    ToolSpec(
        slug="instagram_downloader",
        category="🌐  Web & Multimedia",
        raw_label="📸  Instagram Downloader",
        icon="📸",
        title="Instagram Downloader",
        description="Download photos, videos and reels from\nposts, profiles, stories and highlights.",
        screen_name="InstagramScreen",
        extra="media",
        any_of_modules=("yt_dlp", "gallery_dl"),
        keywords=("instagram", "reels", "stories", "gallery-dl"),
    ),
    ToolSpec(
        slug="web_clipper",
        category="🌐  Web & Multimedia",
        raw_label="📰  Web Clipper",
        icon="📰",
        title="Web Clipper",
        description="Save a web page's main article as clean\nMarkdown or text. Feeds the AI tools.",
        screen_name="WebClipperScreen",
        extra="web",
        required_modules=("requests", "bs4"),
        keywords=("articulo", "web", "markdown", "clip", "scrape"),
    ),
    # ── Utilities ────────────────────────────────────────────────────────────
    ToolSpec(
        slug="metadata",
        category="🔧  Utilities",
        raw_label="🔎  Metadata Extractor",
        icon="🔎",
        title="Metadata Extractor",
        description="Reveal EXIF data from images and PDFs.\nOptional EXIF-strip to remove GPS data.",
        screen_name="MetadataScreen",
        keywords=("exif", "gps", "metadatos", "clean"),
    ),
    ToolSpec(
        slug="password_generator",
        category="🔧  Utilities",
        raw_label="🔐  Password Manager",
        icon="🔐",
        title="Password Manager",
        description="Generate secure passwords or passphrases.\nStrength check via HaveIBeenPwned.",
        screen_name="PasswordScreen",
        keywords=("password", "contraseña", "passphrase", "hibp", "clave"),
    ),
    ToolSpec(
        slug="vault",
        category="🔧  Utilities",
        raw_label="🔒  Encryption Vault",
        icon="🔒",
        title="Encryption Vault",
        description="Encrypt or decrypt files and folders\nwith a password (scrypt + AES-256-GCM).",
        screen_name="VaultScreen",
        extra="crypto",
        required_modules=("cryptography",),
        keywords=("cifrar", "encriptar", "aes", "scrypt", "boveda"),
    ),
    ToolSpec(
        slug="integrity",
        category="🔧  Utilities",
        raw_label="🧾  Integrity Checker",
        icon="🧾",
        title="Integrity Checker",
        description="Create a checksum manifest of a folder\nand verify it later. Detects corruption.",
        screen_name="IntegrityScreen",
        keywords=("sha256", "checksum", "manifest", "integridad", "verify"),
    ),
    ToolSpec(
        slug="env_manager",
        category="🔧  Utilities",
        raw_label="⚙️  Dotenv Manager",
        icon="⚙️",
        title="Dotenv Manager",
        description="Generate .env.example, scan for exposed\n.env files, validate against a template.",
        screen_name="EnvManagerScreen",
        keywords=("env", "dotenv", "secrets", "template"),
    ),
    ToolSpec(
        slug="file_type",
        category="🔧  Utilities",
        raw_label="🔬  File Type Check",
        icon="🔬",
        title="File Type Check",
        description="Verify a file really is what its extension\nclaims, by reading its magic number.",
        screen_name="FileTypeScreen",
        keywords=("magic", "mime", "extension", "tipo", "signature"),
    ),
    ToolSpec(
        slug="flac_check",
        category="🔧  Utilities",
        raw_label="🎼  FLAC Authenticity",
        icon="🎼",
        title="FLAC Authenticity",
        description="Tell real lossless from an MP3 in a\nFLAC costume. Spectrum and checksum.",
        screen_name="FlacCheckScreen",
        keywords=("flac", "lossless", "audio", "spectrogram", "mp3"),
    ),
)

TOOLS_BY_SLUG: Dict[str, ToolSpec] = {spec.slug: spec for spec in TOOLS}
TOOLS_BY_LABEL: Dict[str, ToolSpec] = {spec.raw_label: spec for spec in TOOLS}
TOOLS_BY_STRIPPED_LABEL: Dict[str, ToolSpec] = {spec.raw_label.strip(): spec for spec in TOOLS}
TOOLS_BY_SCREEN: Dict[str, ToolSpec] = {spec.screen_name: spec for spec in TOOLS}


def get_tool(identifier: str) -> Optional[ToolSpec]:
    """Looks up a tool by CLI slug, raw label, stripped label, or screen name."""
    return (
        TOOLS_BY_SLUG.get(identifier)
        or TOOLS_BY_LABEL.get(identifier)
        or TOOLS_BY_STRIPPED_LABEL.get(identifier.strip())
        or TOOLS_BY_SCREEN.get(identifier)
    )


def menu_entries() -> List[Tuple[str, List[Tuple[str, None]]]]:
    """Groups tools by category in the exact structure expected by ``AutomationApp``."""
    categories: Dict[str, List[Tuple[str, None]]] = {}
    for spec in TOOLS:
        categories.setdefault(spec.category, []).append((spec.raw_label, None))
    return list(categories.items())


def tool_info_map() -> Dict[str, Tuple[str, str, str]]:
    """Returns ``{raw_label: (icon, title, description)}`` for the TUI launcher."""
    return {spec.raw_label: (spec.icon, spec.title, spec.description) for spec in TOOLS}


__all__ = [
    "TOOLS",
    "TOOLS_BY_LABEL",
    "TOOLS_BY_SCREEN",
    "TOOLS_BY_SLUG",
    "TOOLS_BY_STRIPPED_LABEL",
    "ToolSpec",
    "get_tool",
    "menu_entries",
    "missing_extra_message",
    "tool_info_map",
]
