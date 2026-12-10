from bs4 import BeautifulSoup

from automation_tools.tools import web_clipper as wc


def test_slug():
    assert wc._slug("¡Hola, Mundo!") == "hola-mundo"
    assert wc._slug("") == "clip"


def test_ws_collapses_whitespace():
    assert wc._ws("a\n\n   b\t c") == "a b c"


def test_get_title_prefers_meta():
    soup = BeautifulSoup('<title>Plain</title>', "html.parser")
    assert wc._get_title(soup) == "Plain"
    soup2 = BeautifulSoup('<meta property="og:title" content="OG Title"><title>Plain</title>', "html.parser")
    assert wc._get_title(soup2) == "OG Title"


def test_extract_main_picks_article():
    body = "x " * 200  # > 200 chars of content
    soup = BeautifulSoup(f"<html><body><nav>menu</nav><article><p>{body}</p></article></body></html>", "html.parser")
    main = wc._extract_main(soup)
    assert main.name == "article"


def test_to_markdown_paragraph():
    soup = BeautifulSoup("<p>Hello <strong>world</strong></p>", "html.parser")
    md = wc._to_markdown(soup.find("p"), "https://x", include_images=False)
    assert "Hello" in md
    assert "**world**" in md


def test_plain_text():
    soup = BeautifulSoup("<div><p>one</p><p>two</p></div>", "html.parser")
    text = wc._plain_text(soup.find("div"))
    assert "one" in text and "two" in text


def test_a_url_it_cannot_parse_is_a_normal_failure(capsys):
    assert wc.run_web_clipper("https://[x") is False
    assert "Could not fetch" in capsys.readouterr().out


# ── HTML → Markdown, one element kind at a time ──────────────────────────────
def _md(html, include_images=True):
    soup = BeautifulSoup(html, "html.parser")
    return wc._cleanup(wc._to_markdown(soup, "https://site.example/dir/page", include_images))


def test_headings_keep_their_level_and_empty_ones_go():
    assert _md("<h1>A</h1><h3>B</h3><h2> </h2>") == "# A\n\n### B"


def test_inline_emphasis_and_empty_wrappers():
    assert _md("<p>x <em> </em><strong></strong>y <b>b</b> <i>i</i></p>") == "x y **b** *i*"


def test_links_resolve_against_the_page_and_fall_back_sensibly():
    html = '<p><a href="/rel">rel</a> <a title="T" href="t"></a> <a>plain</a></p>'
    assert _md(html) == "[rel](https://site.example/rel) [T](https://site.example/dir/t) plain"


def test_images_use_src_or_data_src_and_can_be_left_out():
    html = '<p><img src="a.png" alt="A"> <img data-src="b.jpg"> <img alt="none"></p>'
    assert _md(html) == "![A](https://site.example/dir/a.png) ![](https://site.example/dir/b.jpg)"
    assert _md(html, include_images=False) == ""


def test_lists_are_numbered_and_nested_lists_indented():
    assert _md("<ol><li>one</li><li>two<ul><li>sub</li></ul></li></ol>") == "1. one\n2. two\n\n  - sub"


def test_a_blockquote_quotes_every_line():
    out = _md("<blockquote><p>a</p><p>b</p></blockquote>")
    assert all(line.startswith(">") for line in out.splitlines())
    assert "> a" in out and "> b" in out


def test_code_blocks_stay_verbatim_and_inline_code_is_backticked():
    html = "<pre><code>x = 1\n  y</code></pre><p>use <code> z </code></p>"
    assert _md(html) == "```\nx = 1\n  y\n```\n\nuse `z`"


def test_scripts_are_dropped_and_breaks_kept():
    html = "<div>a<script>s()</script><style>p{}</style>b<br>c<hr>d</div>"
    assert _md(html) == "ab\nc\n\n---\n\nd"


def test_comments_and_empty_blocks_leave_nothing_behind():
    html = "<div>a<!-- note -->b<blockquote> </blockquote></div><ul><li>x</li><li> </li><li>y</li></ul>"
    assert _md(html) == "ab\n\n- x\n- y"
