from datetime import datetime
import os
import re
from typing import Callable, Dict, Optional
from urllib.parse import urljoin, urlparse

from automation_tools.core import cancel, fs, net
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.logger import console, print_error, print_step, print_success, print_warning
from automation_tools.core.registry import missing_extra_message
from automation_tools.core.result import ToolResult, record_result

# Fetch a web page, strip away the chrome (nav, ads, scripts…), isolate the
# main article and save it as clean Markdown or plain text. Built only on
# `requests` + `beautifulsoup4` with the stdlib `html.parser`, so it needs no
# extra binaries and runs the same on Linux, Windows and Termux/Android.
# The saved file chains nicely into the Summarizer and Translator tools.

try:
    import requests
    from bs4 import BeautifulSoup, Comment, NavigableString, Tag
    HAS_DEPS = True
except ImportError:
    HAS_DEPS = False

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0 Safari/537.36 AutomationTools/1.0"
)

# Tags that never carry article content.
_STRIP_TAGS = (
    "script", "style", "noscript", "nav", "header", "footer", "aside",
    "form", "iframe", "svg", "button", "input", "select", "textarea",
)
_CONTENT_HINT = re.compile(r"(article|content|post|entry|main|story|markdown|prose)", re.I)
_JUNK_HINT = re.compile(
    r"(nav|menu|sidebar|footer|header|comment|share|social|advert|\bad-|promo|"
    r"cookie|banner|related|newsletter|subscribe|popup|modal|breadcrumb)",
    re.I,
)


MAX_RESPONSE_BYTES = 10 * 1024 * 1024  # 10 MiB max HTML download


# ── fetching ─────────────────────────────────────────────────────────────────
def _fetch(url: str, timeout: int, max_bytes: int = MAX_RESPONSE_BYTES) -> str:
    """Download a page as text, with SSRF checks, redirect validation, and size cap."""
    resp = net.safe_get(
        url,
        getter=requests.get,
        headers={"User-Agent": USER_AGENT, "Accept-Language": "en,es;q=0.8"},
        timeout=timeout,
        stream=True,
    )
    try:
        resp.raise_for_status()
        raw = net.read_bounded_bytes(resp, max_bytes=max_bytes)
        encoding = resp.encoding
        if not encoding or encoding.lower() == "iso-8859-1":
            encoding = resp.apparent_encoding or encoding or "utf-8"
        return raw.decode(encoding, errors="replace")
    finally:
        close = getattr(resp, "close", None)
        if callable(close):
            close()


# ── content isolation ────────────────────────────────────────────────────────
def _text_len(node) -> int:
    return len(node.get_text(strip=True)) if node else 0


def _attr_blob(node: "Tag") -> str:
    raw_classes = node.get("class")
    if isinstance(raw_classes, (list, tuple)):
        classes = " ".join(str(value) for value in raw_classes)
    else:
        classes = str(raw_classes or "")
    return classes + " " + str(node.get("id") or "")


def _score_candidates(soup: "BeautifulSoup") -> dict[int, float]:
    """Compute paragraph scores for all candidate blocks in one tree pass.

    Calling ``find_all('p')`` for every nested container repeatedly traverses
    the same article.  Aggregate paragraph lengths bottom-up instead, so each
    tag and paragraph is visited once (apart from its normal ancestor walk).
    """
    candidates = ("div", "section", "article")
    totals: dict[int, int] = {}
    scores: dict[int, float] = {}
    tags = soup.find_all(True)
    for node in reversed(tags):
        total = 0
        for child in node.children:
            if not isinstance(child, Tag):
                continue
            if child.name == "p":
                total += len(child.get_text(strip=True))
            else:
                total += totals.get(id(child), 0)
        totals[id(node)] = total
        if node.name in candidates:
            score = float(total)
            blob = _attr_blob(node)
            if _JUNK_HINT.search(blob):
                score *= 0.3
            if _CONTENT_HINT.search(blob):
                score *= 1.5
            scores[id(node)] = score
    return scores


def _extract_main(soup: "BeautifulSoup") -> Optional["Tag"]:
    """Return the subtree most likely to hold the article body."""
    for element in soup(list(_STRIP_TAGS)):
        element.decompose()
    for comment in soup.find_all(string=lambda s: isinstance(s, Comment)):
        comment.extract()

    # Trust semantic containers first.
    for selector in ("article", "main", "[role=main]"):
        node = soup.select_one(selector)
        if node and _text_len(node) > 200:
            return node

    # Otherwise pick the highest-scoring block container.
    best, best_score = None, 0.0
    scores = _score_candidates(soup)
    for node in soup.find_all(["div", "section", "article"]):
        score = scores.get(id(node), 0.0)
        if score > best_score:
            best, best_score = node, score
    return best or soup.body or soup


# ── HTML → Markdown ──────────────────────────────────────────────────────────
def _ws(text: str) -> str:
    return re.sub(r"\s+", " ", text)


def _to_markdown(node, base_url: str, include_images: bool) -> str:
    """Recursively render an element subtree into Markdown."""
    if isinstance(node, NavigableString):
        if isinstance(node, Comment):
            return ""
        return _ws(str(node))
    if not isinstance(node, Tag):
        return ""
    # Any tag without a renderer of its own (div, section, span, li,
    # article…) is a plain container: only its children count.
    render = _RENDERERS.get(node.name.lower(), _md_children)
    return render(node, base_url, include_images)


# Every renderer takes (node, base_url, include_images) and returns Markdown.
_Renderer = Callable[["Tag", str, bool], str]


def _md_children(node: "Tag", base_url: str, include_images: bool) -> str:
    """Markdown for all of a node's children."""
    return "".join(_to_markdown(c, base_url, include_images) for c in node.children)


def _md_literal(text: str) -> _Renderer:
    """A renderer that ignores the node and returns `text` (br, hr, scripts)."""
    return lambda node, base_url, include_images: text


def _md_wrapped(before: str, after: str) -> _Renderer:
    """A renderer that wraps the node's Markdown, or drops the node when it is empty."""
    def render(node: "Tag", base_url: str, include_images: bool) -> str:
        inner = _md_children(node, base_url, include_images).strip()
        return f"{before}{inner}{after}" if inner else ""
    return render


def _md_code(node: "Tag", base_url: str, include_images: bool) -> str:
    # Inside <pre> the block renderer already took the text verbatim.
    if node.find_parent("pre") is not None:
        return _md_children(node, base_url, include_images)
    inner = node.get_text().strip()
    return f"`{inner}`" if inner else ""


_SAFE_LINK_SCHEMES = frozenset({"http", "https", "mailto", ""})


def _safe_href(raw: str, base_url: str) -> str:
    """Resolves a link against ``base_url`` and drops unsafe schemes (``javascript:``, ``data:``)."""
    cleaned = raw.strip()
    if not cleaned:
        return ""
    scheme = urlparse(cleaned).scheme.lower()
    if scheme and scheme not in _SAFE_LINK_SCHEMES:
        return ""
    resolved = urljoin(base_url, cleaned)
    if urlparse(resolved).scheme.lower() not in _SAFE_LINK_SCHEMES:
        return ""
    return resolved.replace(")", "%29").replace("(", "%28")


def _md_link(node: "Tag", base_url: str, include_images: bool) -> str:
    inner = _md_children(node, base_url, include_images).strip() or str(node.get("title") or "")
    href = _safe_href(str(node.get("href") or ""), base_url)
    if not (inner and href):
        return inner
    escaped_inner = inner.replace("[", r"\[").replace("]", r"\]")
    return f"[{escaped_inner}]({href})"


def _md_image(node: "Tag", base_url: str, include_images: bool) -> str:
    if not include_images:
        return ""
    src = _safe_href(str(node.get("src") or node.get("data-src") or ""), base_url)
    if not src:
        return ""
    alt = str(node.get("alt") or "").replace("[", r"\[").replace("]", r"\]")
    return f"![{alt}]({src})"


def _md_blockquote(node: "Tag", base_url: str, include_images: bool) -> str:
    inner = _md_children(node, base_url, include_images).strip()
    if not inner:
        return ""
    quoted = "\n".join(f"> {line}" for line in inner.splitlines())
    return f"\n\n{quoted}\n\n"


def _md_pre(node: "Tag", base_url: str, include_images: bool) -> str:
    body = node.get_text().rstrip()
    return f"\n\n```\n{body}\n```\n\n" if body else ""


def _md_list(node: "Tag", base_url: str, include_images: bool) -> str:
    ordered = node.name.lower() == "ol"
    lines = []
    for i, li in enumerate(node.find_all("li", recursive=False), 1):
        item = _to_markdown(li, base_url, include_images).strip()
        if not item:
            continue
        prefix = f"{i}. " if ordered else "- "
        lines.append(prefix + item.replace("\n", "\n  "))
    body = "\n".join(lines)
    return f"\n\n{body}\n\n" if body else ""


_RENDERERS: Dict[str, _Renderer] = {
    "script": _md_literal(""),
    "style": _md_literal(""),
    "noscript": _md_literal(""),
    "br": _md_literal("  \n"),
    "hr": _md_literal("\n\n---\n\n"),
    "strong": _md_wrapped("**", "**"),
    "b": _md_wrapped("**", "**"),
    "em": _md_wrapped("*", "*"),
    "i": _md_wrapped("*", "*"),
    "p": _md_wrapped("\n\n", "\n\n"),
    **{f"h{level}": _md_wrapped(f"\n\n{'#' * level} ", "\n\n") for level in range(1, 7)},
    "code": _md_code,
    "a": _md_link,
    "img": _md_image,
    "blockquote": _md_blockquote,
    "pre": _md_pre,
    "ul": _md_list,
    "ol": _md_list,
}


def _cleanup(markdown: str) -> str:
    markdown = re.sub(r"[ \t]+\n", "\n", markdown)
    markdown = re.sub(r"\n{3,}", "\n\n", markdown)
    return markdown.strip()


def _plain_text(node) -> str:
    lines = [ln.strip() for ln in node.get_text("\n").splitlines()]
    return "\n\n".join(ln for ln in lines if ln)


# ── metadata ─────────────────────────────────────────────────────────────────
def _meta(soup: "BeautifulSoup", *names: str) -> str:
    for name in names:
        tag = soup.find("meta", attrs={"property": name}) or soup.find("meta", attrs={"name": name})
        if tag and tag.get("content"):
            return str(tag["content"]).strip()
    return ""


def _get_title(soup: "BeautifulSoup") -> str:
    title = _meta(soup, "og:title", "twitter:title")
    if title:
        return title
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    if h1:
        return h1.get_text(strip=True)
    return "Untitled clip"


def _slug(title: str) -> str:
    slug = re.sub(r"[^\w\s-]", "", title).strip().lower()
    slug = re.sub(r"[\s_-]+", "-", slug)
    return slug[:60] or "clip"


def _assemble(title: str, url: str, soup: "BeautifulSoup", body: str, fmt: str) -> str:
    description = _meta(soup, "og:description", "description")
    author = _meta(soup, "author", "article:author")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M")
    if fmt == "text":
        head = [title, "", f"Source: {url}", f"Clipped: {stamp}"]
        if author:
            head.insert(3, f"Author: {author}")
        return "\n".join(head) + "\n\n" + ("-" * 60) + "\n\n" + body
    # markdown
    head = [f"# {title}", "", f"> **Source:** <{url}>  ", f"> **Clipped:** {stamp}  "]
    if author:
        head.append(f"> **Author:** {author}  ")
    if description:
        head.append(f">\n> {description}")
    return "\n".join(head) + "\n\n---\n\n" + body


# ── main entry ───────────────────────────────────────────────────────────────
def run_web_clipper(
    url: str,
    out_path: Optional[str] = None,
    fmt: str = "markdown",
    include_images: bool = True,
    save: bool = False,
    timeout: int = 20,
) -> bool:
    """Clip the main article of a web page to clean Markdown or plain text.

    The scheme defaults to https:// when `url` omits it. With `save` on and no
    `out_path`, the filename comes from the page title.
    """
    if not HAS_DEPS:
        print_error(missing_extra_message("web", "requests/beautifulsoup4"))
        return False

    url = url.strip()
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url

    print_step(f"Fetching {url} …")
    try:
        html = cancel.interruptible(lambda: _fetch(url, timeout))
    except requests.exceptions.Timeout:
        print_error(f"The request timed out after {timeout}s.")
        return False
    except (requests.exceptions.RequestException, ValueError) as e:
        # ValueError is _fetch rejecting the URL, or urlparse choking on it.
        print_error(f"Could not fetch the page: {e}")
        return False

    soup = BeautifulSoup(html, "html.parser")
    title = _get_title(soup)
    main = _extract_main(soup)
    if main is None or _text_len(main) < 50:
        print_warning("Could not isolate the article — using the whole page text.")
        main = soup.body or soup

    fmt = "text" if fmt.lower() in ("text", "txt", "plain") else "markdown"
    if fmt == "text":
        body = _plain_text(main)
    else:
        body = _cleanup(_to_markdown(main, url, include_images))

    if not body.strip():
        print_error("No readable content was found on the page.")
        return False

    document = _assemble(title, url, soup, body, fmt)
    print_step(f"“{title}” — ~{len(body.split())} words extracted.")

    # Render a styled preview in the console / TUI log.
    try:
        if fmt == "markdown":
            from rich.markdown import Markdown
            console.print(Markdown(document))
        else:
            console.print(document)
    # Preview only: if the page's Markdown cannot be rendered, show it as plain text.
    except Exception:
        console.print(document)

    # Persist if requested.
    saved_path: Optional[str] = None
    if out_path or save:
        ext = ".txt" if fmt == "text" else ".md"
        target = out_path.strip() if out_path and out_path.strip() else f"{_slug(title)}{ext}"
        if not os.path.splitext(target)[1]:
            target += ext
        try:
            with fs.atomic_write(target, mode="w", encoding="utf-8") as fh:
                fh.write(document)
            saved_path = target
            print_success(f"Saved to '{target}'  ({len(document)} chars)")
        except OSError as e:
            print_error(f"Could not write '{target}': {e}")
            return False
    else:
        print_success("Done. Enable 'Save to file' to keep a copy.")

    record_result(ToolResult(
        ok=True,
        data={"title": title, "url": url, "format": fmt, "words": len(body.split())},
        files=[saved_path] if saved_path else [],
        text=document,
    ))
    return True


# ── CLI ────────────────────────────────────────────────────────────────────────
def main() -> None:
    """CLI entry point for the Web Clipper."""
    parser = ArgumentParser(description="Clip a web page's main article to Markdown or text.")
    parser.add_argument("url", help="Page URL.")
    parser.add_argument("--text", action="store_true", help="Output plain text instead of Markdown.")
    parser.add_argument("--no-images", action="store_true", help="Drop image references (Markdown only).")
    parser.add_argument("--out", help="Output file path.")
    parser.add_argument("--save", action="store_true", help="Save with an auto-generated filename.")
    parser.add_argument("--timeout", type=int_range(1), default=20, help="Network timeout in seconds (default 20).")
    args = parser.parse_args()

    run_cli(lambda: run_web_clipper(
        args.url,
        out_path=args.out,
        fmt="text" if args.text else "markdown",
        include_images=not args.no_images,
        save=args.save,
        timeout=args.timeout,
    ))


if __name__ == "__main__":
    main()
