"""Pure-Python document readers for ``tools/pdf_builder.py``.

Reads Office XML containers (.docx, .odt, .pptx) and plain text formats (.txt,
.md, .markdown, .csv) into a uniform list of ``Block`` objects using only the
Python standard library, enforcing Zip-bomb size caps and DOCTYPE/ENTITY guards.
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
import os
import re
from typing import Callable, Dict, List, Optional
import xml.etree.ElementTree as ET  # nosec B405 - safe here, see _read_xml_from_zip
import zipfile

# ── Formats ──────────────────────────────────────────────────────────────────
OFFICE_EXTS = {".docx", ".odt", ".pptx"}
TEXT_EXTS = {".txt", ".md", ".markdown", ".csv"}
IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tiff", ".tif", ".gif"}
DOCUMENT_EXTS = OFFICE_EXTS | TEXT_EXTS
SUPPORTED_EXTS = DOCUMENT_EXTS | IMAGE_EXTS | {".pdf"}

# XML namespaces. A .docx and a .pptx are both OOXML but their text lives under
# different namespaces, and .odt is ODF, so all three need naming.
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_A = "http://schemas.openxmlformats.org/drawingml/2006/main"
_ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_ODF_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"

MAX_OFFICE_XML_BYTES = 32 * 1024 * 1024  # 32 MiB per XML member
_UNSAFE_XML_DECL = re.compile(rb"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


@dataclass(slots=True)
class Block:
    """One piece of a document, already stripped of its original formatting.

    `kind` is "h1".."h3", "p", "li", "table" or "break" (a forced page break,
    used between slides). Only tables carry `rows`.
    """
    kind: str
    text: str = ""
    rows: List[List[str]] = field(default_factory=list)


# ── Office readers (standard library only) ───────────────────────────────────
def _q(namespace: str, tag: str) -> str:
    return f"{{{namespace}}}{tag}"


def _heading_level(style: Optional[str]) -> Optional[str]:
    """Maps a Word paragraph style onto h1..h3, or None for body text.

    Word stores style ids rather than names, built from the localised name with
    every non-ASCII letter dropped, so a Spanish "Título 1" arrives as "Ttulo1".
    That is why "ttulo" is matched next to "titulo", "titre" and "head".
    """
    if not style:
        return None
    match = re.search(r"(\d+)", style)
    lowered = style.lower()
    if "head" in lowered or "titre" in lowered or "titulo" in lowered or "ttulo" in lowered:
        level = int(match.group(1)) if match else 1
        return f"h{min(max(level, 1), 3)}"
    if lowered.startswith("title"):
        return "h1"
    return None


def _read_xml_from_zip(
    archive: zipfile.ZipFile,
    member_name: str,
    max_bytes: int = MAX_OFFICE_XML_BYTES,
) -> ET.Element:
    """Safely reads and parses an XML entry from an Office zip container.

    Enforces an uncompressed size cap (Zip bomb defense) and rejects XML
    DOCTYPE/ENTITY declarations (Billion Laughs / XXE defense) while relying
    solely on the Python standard library.
    """
    info = archive.getinfo(member_name)
    if info.file_size > max_bytes:
        raise ValueError(
            f"XML member '{member_name}' exceeds maximum allowed size ({max_bytes} bytes)"
        )
    with archive.open(info) as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(
            f"XML member '{member_name}' exceeds maximum allowed size ({max_bytes} bytes)"
        )
    if _UNSAFE_XML_DECL.search(raw):
        raise ValueError(f"Unsafe XML declaration (DOCTYPE/ENTITY) in '{member_name}'")
    # Python 3.11+ bundles expat >= 2.4.1, which caps entity expansion (billion
    # laughs, quadratic blowup), and ElementTree never resolves external entities.
    return ET.fromstring(raw)  # nosec B314 # noqa: S314


def read_docx(path: str) -> List[Block]:
    """Paragraphs, headings, list items and tables out of a .docx."""
    with zipfile.ZipFile(path) as archive:
        root = _read_xml_from_zip(archive, "word/document.xml")

    body = root.find(_q(_W, "body"))
    if body is None:
        return []

    blocks: List[Block] = []
    for node in body:
        if node.tag == _q(_W, "p"):
            text = "".join(t.text or "" for t in node.iter(_q(_W, "t"))).strip()
            if not text:
                continue
            properties = node.find(_q(_W, "pPr"))
            style = None
            numbered = False
            if properties is not None:
                style_node = properties.find(_q(_W, "pStyle"))
                if style_node is not None:
                    style = style_node.get(_q(_W, "val"))
                numbered = properties.find(_q(_W, "numPr")) is not None
            level = _heading_level(style)
            if level:
                blocks.append(Block(level, text))
            elif numbered or (style or "").lower().startswith("list"):
                blocks.append(Block("li", text))
            else:
                blocks.append(Block("p", text))
        elif node.tag == _q(_W, "tbl"):
            rows = []
            for row in node.iter(_q(_W, "tr")):
                cells = [
                    "".join(t.text or "" for t in cell.iter(_q(_W, "t"))).strip()
                    for cell in row.findall(_q(_W, "tc"))
                ]
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append(Block("table", rows=rows))
    return blocks


def read_odt(path: str) -> List[Block]:
    """Headings, paragraphs, list items and tables out of an .odt.

    Walks the tree recursively instead of using flat ``root.iter()`` so table
    cells and list items are emitted once rather than duplicated as standalone
    paragraphs afterwards.
    """
    with zipfile.ZipFile(path) as archive:
        root = _read_xml_from_zip(archive, "content.xml")

    blocks: List[Block] = []
    h_tag = _q(_ODF_TEXT, "h")
    list_tag = _q(_ODF_TEXT, "list")
    p_tag = _q(_ODF_TEXT, "p")
    table_tag = _q(_ODF_TABLE, "table")
    row_tag = _q(_ODF_TABLE, "table-row")
    cell_tag = _q(_ODF_TABLE, "table-cell")

    def _walk(node: ET.Element) -> None:
        if node.tag == h_tag:
            text = "".join(node.itertext()).strip()
            if text:
                level = node.get(_q(_ODF_TEXT, "outline-level")) or "1"
                try:
                    number = min(max(int(level), 1), 3)
                except ValueError:
                    number = 1
                blocks.append(Block(f"h{number}", text))
            return
        if node.tag == list_tag:
            for item in node.iter(p_tag):
                text = "".join(item.itertext()).strip()
                if text:
                    blocks.append(Block("li", text))
            return
        if node.tag == table_tag:
            rows = []
            for row in node.iter(row_tag):
                cells = [
                    "".join(cell.itertext()).strip()
                    for cell in row.findall(cell_tag)
                ]
                if any(cells):
                    rows.append(cells)
            if rows:
                blocks.append(Block("table", rows=rows))
            return
        if node.tag == p_tag:
            text = "".join(node.itertext()).strip()
            if text:
                blocks.append(Block("p", text))
            return
        for child in node:
            _walk(child)

    _walk(root)
    return blocks


def read_pptx(path: str) -> List[Block]:
    """One page per slide: the first line becomes the heading, the rest bullets."""
    with zipfile.ZipFile(path) as archive:
        names = [
            name for name in archive.namelist()
            if re.fullmatch(r"ppt/slides/slide\d+\.xml", name)
        ]

        # slide10 must not sort before slide2.
        def slide_number(name: str) -> int:
            """Number in the slide's file name, used to keep the slides in order."""
            match = re.search(r"(\d+)", os.path.basename(name))
            return int(match.group(1)) if match else 0

        names.sort(key=slide_number)

        blocks: List[Block] = []
        for index, name in enumerate(names):
            root = _read_xml_from_zip(archive, name)
            lines = []
            for paragraph in root.iter(_q(_A, "p")):
                text = "".join(t.text or "" for t in paragraph.iter(_q(_A, "t"))).strip()
                if text:
                    lines.append(text)
            if not lines:
                continue
            if index:
                blocks.append(Block("break"))
            blocks.append(Block("h1", lines[0]))
            blocks.extend(Block("li", line) for line in lines[1:])
    return blocks


# ── Text readers ─────────────────────────────────────────────────────────────
def _read_text_file(path: str) -> str:
    with open(path, encoding="utf-8", errors="replace") as handle:
        return handle.read()


def read_plain(path: str) -> List[Block]:
    """A .txt becomes one block per blank-line-separated paragraph."""
    text = _read_text_file(path)
    return [
        Block("p", " ".join(chunk.split()))
        for chunk in re.split(r"\n\s*\n", text)
        if chunk.strip()
    ]


def read_markdown(path: str) -> List[Block]:
    """Headings, bullet and numbered lists, fenced code and paragraphs."""
    blocks: List[Block] = []
    paragraph: List[str] = []
    in_code = False

    def flush() -> None:
        """Closes the paragraph being collected, if there is one."""
        if paragraph:
            blocks.append(Block("p", " ".join(paragraph)))
            paragraph.clear()

    for raw in _read_text_file(path).splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            flush()
            in_code = not in_code
            continue
        if in_code:
            blocks.append(Block("p", raw))
            continue
        if not line.strip():
            flush()
            continue
        heading = re.match(r"^(#{1,6})\s+(.*)$", line)
        if heading:
            flush()
            level = min(len(heading.group(1)), 3)
            blocks.append(Block(f"h{level}", heading.group(2).strip()))
            continue
        item = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if item:
            flush()
            blocks.append(Block("li", item.group(1).strip()))
            continue
        paragraph.append(line.strip())
    flush()
    return blocks


def read_csv(path: str) -> List[Block]:
    """A .csv becomes a single table block, delimiter sniffed from the file."""
    with open(path, encoding="utf-8", errors="replace", newline="") as handle:
        sample = handle.read(8192)
        handle.seek(0)
        try:
            dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = [[(cell or "").strip() for cell in row] for row in csv.reader(handle, dialect)]
    rows = [row for row in rows if any(row)]
    return [Block("table", rows=rows)] if rows else []


_READERS: Dict[str, Callable[[str], List[Block]]] = {
    ".docx": read_docx,
    ".odt": read_odt,
    ".pptx": read_pptx,
    ".txt": read_plain,
    ".md": read_markdown,
    ".markdown": read_markdown,
    ".csv": read_csv,
}


def extract_blocks(path: str) -> List[Block]:
    """Reads any supported document into blocks. Raises ValueError on the rest."""
    ext = os.path.splitext(path)[1].lower()
    reader = _READERS.get(ext)
    if reader is None:
        raise ValueError(f"cannot read '{ext}' as a document")
    return reader(path)
