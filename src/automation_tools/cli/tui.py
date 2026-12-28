from __future__ import annotations

from textual.css.query import QueryError
from datetime import datetime
import difflib
import re
from typing import Callable, Iterable, Optional, cast

from rich.text import Text

from textual import events, on
from textual.app import App, ComposeResult
from textual.binding import Binding
from textual.containers import Grid, Vertical, VerticalScroll
from textual.widgets import Footer, Input, Static

from automation_tools.ai.base import UnknownProviderError
from automation_tools.ai.registry import PROVIDERS, resolve_name
from automation_tools.core.config import get_env_var
from automation_tools.core.logger import ASCII_TITLE, PALETTE, _gradient_text
from automation_tools.core.registry import get_tool, tool_info_map


# ── Per-tool presentation: raw label → (icon, name, short description) ──────
TOOL_INFO: dict[str, tuple[str, str, str]] = tool_info_map()


def _key_status() -> str:
    """Hero-banner fragment reporting the key for the provider actually in use.

    It checks the selected provider's own variable. Looking at one fixed key
    instead would be wrong both ways: it would tell a correctly configured user
    they had no key, and tell someone whose provider has no key that they were
    ready, just because another provider's key happened to be exported.
    """
    try:
        spec = PROVIDERS[resolve_name()]
    except UnknownProviderError:
        # $AI_PROVIDER names a provider that does not exist. Reporting some
        # other provider's key here would bury the real problem, so name it.
        return "[#ef4444]✗ unknown $AI_PROVIDER[/]"
    if not spec.requires_key:
        state = "[#22c55e]✓ local[/]"
    else:
        state = ("[#22c55e]✓ set[/]" if get_env_var(spec.env_key)
                 else "[#ef4444]✗ not set[/]")
    return f"[#94a3b8]{spec.label} key[/] {state}"


# ── Search box ──────────────────────────────────────────────────────────────
class SearchInput(Input):
    """Filter box. Down / Enter hand focus over to the first matching card."""

    BINDINGS = [
        Binding("down", "to_grid", show=False),
        Binding("enter", "to_grid", show=False),
    ]

    def action_to_grid(self) -> None:
        """Moves focus from the search box to the first visible tool card."""
        cast(AutomationApp, self.app).focus_first_card()


# ── Fuzzy search helper ─────────────────────────────────────────────────────
_WORD_SPLIT_RE = re.compile(r"[^a-z0-9]+")


def _subsequence_score(token: str, candidate: str) -> Optional[float]:
    """Returns a compactness score in (0, 1] when `token` is an ordered subsequence of `candidate`."""
    if len(token) < 3 or len(token) > len(candidate):
        return None
    idx = 0
    first = -1
    last = -1
    for pos, ch in enumerate(candidate):
        if ch == token[idx]:
            if first < 0:
                first = pos
            last = pos
            idx += 1
            if idx == len(token):
                break
    if idx != len(token):
        return None
    span = last - first + 1
    density = len(token) / span
    # Require reasonable compactness so random letters spread across a long
    # sentence do not match unrelated tools.
    if density < 0.45:
        return None
    return 0.5 + 0.3 * density


def _token_score(token: str, candidates: Iterable[str]) -> Optional[float]:
    """Scores one search token against candidate fields (exact, subsequence, or typo)."""
    best: Optional[float] = None
    for raw in candidates:
        cand = raw.lower().strip()
        if not cand:
            continue
        score: Optional[float] = None
        if token == cand:
            score = 1.0
        elif cand.startswith(token):
            score = 0.95
        elif token in cand:
            score = 0.85
        else:
            sub = _subsequence_score(token, cand)
            if sub is not None:
                score = sub
            elif len(token) >= 4:
                for word in _WORD_SPLIT_RE.split(cand):
                    if len(word) < 3:
                        continue
                    ratio = difflib.SequenceMatcher(None, token, word).ratio()
                    if ratio >= 0.74:
                        score = max(score or 0.0, 0.4 + 0.35 * ratio)
        if score is not None and (best is None or score > best):
            best = score
    return best


def fuzzy_match_score(
    query: str,
    candidates: Iterable[str],
    *,
    extra: Optional[str] = None,
    available: bool = True,
) -> Optional[float]:
    """Fuzzy matcher supporting multi-word tokens, slugs, typos, and extra filters.

    Special tokens:
      - ``extra:<name>`` matches tools belonging to that optional extra.
      - ``missing`` matches tools whose optional extra is not installed.
      - ``installed`` / ``ready`` matches tools currently runnable.
    """
    tokens = [t for t in query.strip().lower().split() if t]
    if not tokens:
        return 1.0

    cand_list = [c for c in candidates if c]
    total = 0.0
    for token in tokens:
        if token.startswith("extra:"):
            wanted = token.split(":", 1)[1].strip()
            if wanted and (extra or "").lower() != wanted:
                return None
            total += 1.0
            continue
        if token in ("missing", "faltante"):
            if available:
                return None
            total += 1.0
            continue
        if token in ("installed", "ready", "instalado"):
            if not available:
                return None
            total += 1.0
            continue

        score = _token_score(token, cand_list)
        if score is None:
            return None
        total += score

    return total / len(tokens)


# ── Tool card: a focusable, clickable tile in the grid ──────────────────────
class ToolCard(Static):
    """One launchable tool. Click or press Enter to open its screen."""

    can_focus = True

    def __init__(self, raw_label: str, icon: str, name: str, desc: str) -> None:
        super().__init__(f"{icon}  {name}")
        self.raw_label = raw_label
        self.tool_name = name
        self.tool_desc = " ".join(desc.split())  # collapse the 2-line blurb
        spec = get_tool(raw_label)
        if spec is not None and not spec.is_available():
            self.add_class("extra-missing")

    def on_focus(self) -> None:
        """Shows this tool's description in the detail line."""
        cast(AutomationApp, self.app).show_detail(self)

    def on_click(self) -> None:
        """Focuses and opens the tool."""
        self.focus()
        cast(AutomationApp, self.app).launch_card(self)

    def on_key(self, event: events.Key) -> None:
        """Enter opens the tool; the arrow keys move between cards."""
        if event.key == "enter":
            event.stop()
            cast(AutomationApp, self.app).launch_card(self)
        elif event.key in ("up", "down", "left", "right"):
            event.stop()
            cast(AutomationApp, self.app).nav(self, event.key)


# ── Home / launcher app ─────────────────────────────────────────────────────
class AutomationApp(App):
    TITLE = "Automation Tools"

    # Below this width the ASCII banner is swapped for a one-line title.
    _COMPACT_WIDTH = 72

    CSS = """
Screen {
    background: #080810;
}

#hero-wrap {
    height: auto;
    background: #0d0d1a;
    border: heavy #7c3aed;
    margin: 1 2 0 2;
    padding: 1 2;
    align-horizontal: center;
}
#hero {
    width: auto;
    height: auto;
    content-align: center middle;
}
#hero-stats {
    width: 1fr;
    height: 1;
    text-align: center;
    margin-top: 1;
}

#search {
    margin: 1 2 0 2;
    border: tall #475569;
    background: #11111d;
    color: #e2e8f0;
}
#search:focus {
    border: tall #22d3ee;
    background: #1a1a2e;
}

#detail {
    height: 1;
    margin: 0 3 0 3;
    color: #64748b;
    text-style: italic;
}

#grid-scroll {
    height: 1fr;
    padding: 0 1 1 1;
    scrollbar-color: #7c3aed #080810;
    scrollbar-color-active: #22d3ee #080810;
    scrollbar-corner-color: #080810;
}

.cat-block {
    height: auto;
}
.cat-title {
    color: #7c3aed;
    text-style: bold;
    margin: 1 2 0 2;
    height: 1;
}
.card-grid {
    height: auto;
    grid-rows: 3;
    grid-gutter: 1 2;
    margin: 0 1 0 1;
}

ToolCard {
    height: 3;
    border: heavy #1f2937;
    background: #0d0d1a;
    color: #94a3b8;
    content-align: center middle;
    text-align: center;
    text-wrap: nowrap;
    text-overflow: ellipsis;
}
ToolCard:hover {
    border: heavy #7c3aed;
    color: #e2e8f0;
}
ToolCard:focus {
    border: heavy #22d3ee;
    background: #1a0a2e;
    color: #22d3ee;
    text-style: bold;
}
ToolCard.extra-missing {
    border: dashed #78350f;
    color: #64748b;
}
ToolCard.extra-missing:focus {
    border: heavy #f59e0b;
    color: #fbbf24;
}

#empty {
    width: 1fr;
    height: auto;
    margin: 2 2 0 2;
    text-align: center;
    color: #64748b;
}

Footer {
    background: #0d0d1a;
    color: #7c3aed;
}
"""

    BINDINGS = [
        Binding("slash", "focus_search", "Search"),
        Binding("q", "quit_app", "Quit"),
        Binding("escape", "handle_escape", "Quit", show=False),
    ]

    # The home screen's keys. They are bound on the app, so `check_action`
    # keeps them to the home screen: on top of a tool, "q" with a switch, radio
    # list or button focused would otherwise close everything, even mid-run,
    # and the footer would advertise them there.
    _HOME_ONLY_ACTIONS = frozenset({"quit_app", "focus_search", "handle_escape"})

    def check_action(self, action: str, parameters: tuple[object, ...]) -> Optional[bool]:
        """Keeps the home-screen bindings to the home screen."""
        if action in self._HOME_ONLY_ACTIONS and len(self.screen_stack) > 1:
            return False
        return True

    def __init__(self, menu_entries: list, history: list,
                 record_use: Optional[Callable] = None,
                 initial_tool: Optional[str] = None) -> None:
        super().__init__()
        self._menu_entries = menu_entries
        self._history = history
        self._record_use = record_use or (lambda _: None)
        self._initial_tool = initial_tool
        # raw label → (icon, name, desc), keyed by the stripped label.
        self._info = {k.strip(): v for k, v in TOOL_INFO.items()}

    # ── layout ──────────────────────────────────────────────────────────
    def compose(self) -> ComposeResult:
        """Banner, search box, detail line and the grid of tool cards."""
        with Vertical(id="hero-wrap"):
            yield Static("", id="hero")
            yield Static("", id="hero-stats")
        yield SearchInput(placeholder="Search tools…   (press / )", id="search")
        yield Static("", id="detail")
        with VerticalScroll(id="grid-scroll"):
            recent = [h for h in self._history if h in self._info]
            if recent:
                yield from self._category_block("🕘  Recent", recent[:5])
            for group_label, entries in self._menu_entries:
                labels = [label.strip() for label, _ in entries]
                yield from self._category_block(group_label, labels)
            yield Static("[dim]No tools match your search.[/]", id="empty")
        yield Footer()

    def _category_block(self, title: str, raw_labels: list[str]) -> ComposeResult:
        with Vertical(classes="cat-block"):
            yield Static(title, classes="cat-title")
            with Grid(classes="card-grid"):
                for rl in raw_labels:
                    icon, name, desc = self._info.get(rl, ("🔧", rl, ""))
                    yield ToolCard(rl, icon, name, desc)

    # ── lifecycle ───────────────────────────────────────────────────────
    def on_mount(self) -> None:
        """Shows the stats and finishes the layout once the first paint has settled."""
        self.query_one("#empty").display = False
        self._set_stats()
        # Widths/regions aren't final until the first paint settles.
        self.call_after_refresh(self._post_mount)

    def _post_mount(self) -> None:
        self._relayout()
        self.focus_first_card()
        if self._initial_tool:
            self.launch_tool(self._initial_tool)

    def on_resize(self, event: events.Resize) -> None:
        # event.size, not self.size: this handler runs before Textual's own,
        # so self.size still holds the previous dimensions here.
        """Adapts the banner and the grid to the new terminal width."""
        self._relayout(event.size.width)

    # ── rendering helpers ────────────────────────────────────────────────
    def _set_stats(self) -> None:
        n_tools = sum(len(entries) for _, entries in self._menu_entries)
        when = datetime.now().strftime("%Y-%m-%d  %H:%M")
        self.query_one("#hero-stats", Static).update(
            f"[#a78bfa]{n_tools} tools[/]   [#374151]·[/]   "
            f"{_key_status()}   [#374151]·[/]   "
            f"[#64748b]{when}[/]"
        )

    def _relayout(self, width: Optional[int] = None) -> None:
        # A Resize can arrive before compose finishes (or during teardown);
        # bail out quietly if the widgets aren't in the DOM yet.
        # The home screen sits at the bottom of the stack and `self.query` only
        # sees the screen on top, so the widgets are looked up on the home
        # screen itself; otherwise a resize while a tool is open would be lost.
        try:
            home = self.screen_stack[0]
            hero = home.query_one("#hero", Static)
        except QueryError:  # not mounted yet
            return
        width = width or self.size.width or 80
        # Hero banner: full ASCII art when wide, compact title when narrow.
        if width < self._COMPACT_WIDTH:
            hero.update(Text("⚡  AUTOMATION TOOLS",
                             style=f"bold {PALETTE['accent']}", justify="center"))
        else:
            hero.update(_gradient_text(ASCII_TITLE, PALETTE["primary"], PALETTE["accent"]))
        # Responsive columns, keeping each card at roughly 24 cells or wider.
        available = max(20, width - 6)
        columns = max(1, available // 24)
        for grid in home.query(".card-grid"):
            grid.styles.grid_size_columns = columns

    # ── navigation / focus ────────────────────────────────────────────────
    def focus_first_card(self) -> None:
        """Focuses the first card the search filter leaves visible."""
        for card in self.query(ToolCard):
            if card.display:
                card.focus()
                card.scroll_visible()
                return

    def nav(self, current: ToolCard, key: str) -> None:
        """Geometric 2D move to the nearest visible card in `key` direction."""
        cards = [c for c in self.query(ToolCard) if c.display]
        cr = current.region
        cx, cy = cr.x + cr.width / 2, cr.y + cr.height / 2
        dx = {"left": -1, "right": 1}.get(key, 0)
        dy = {"up": -1, "down": 1}.get(key, 0)

        best, best_score = None, float("inf")
        for c in cards:
            if c is current:
                continue
            r = c.region
            ox, oy = r.x + r.width / 2, r.y + r.height / 2
            if dx > 0 and ox <= cx:
                continue
            if dx < 0 and ox >= cx:
                continue
            if dy > 0 and oy <= cy:
                continue
            if dy < 0 and oy >= cy:
                continue
            # Distance along the travel axis, penalising perpendicular drift.
            if dx != 0:
                score = abs(ox - cx) + abs(oy - cy) * 3
            else:
                score = abs(oy - cy) + abs(ox - cx) * 3
            if score < best_score:
                best, best_score = c, score

        if best is not None:
            best.focus()
            best.scroll_visible()
        elif dy < 0:
            # Already on the top row, so step up into the search box.
            self.query_one("#search", Input).focus()

    def show_detail(self, card: ToolCard) -> None:
        """Shows the focused tool's name, description and extra hint in the detail line."""
        try:
            detail = self.query_one("#detail", Static)
        except QueryError:  # not mounted yet
            return
        desc = f"  —  [#64748b]{card.tool_desc}[/]" if card.tool_desc else ""
        spec = get_tool(card.raw_label)
        hint = spec.install_hint() if spec else None
        extra_note = (
            f"   [#f59e0b]· needs: {hint}[/]"
            if hint else "   [dim #475569]· Enter to launch[/]"
        )
        detail.update(f"[#94a3b8]{card.tool_name}[/]{desc}{extra_note}")

    # ── search ────────────────────────────────────────────────────────────
    @on(Input.Changed, "#search")
    def _filter(self, event: Input.Changed) -> None:
        query = event.value.strip()
        any_match = False
        best_card: Optional[ToolCard] = None
        best_score = -1.0
        for block in self.query(".cat-block"):
            block_match = False
            for card in block.query(ToolCard):
                spec = get_tool(card.raw_label)
                candidates = [card.tool_name, card.tool_desc]
                extra: Optional[str] = None
                available = True
                if spec is not None:
                    candidates.extend((spec.slug, spec.category, *spec.keywords))
                    if spec.extra:
                        candidates.append(spec.extra)
                    extra = spec.extra
                    available = spec.is_available()
                score = fuzzy_match_score(
                    query, candidates, extra=extra, available=available,
                )
                match = score is not None
                card.display = match
                if match and score is not None and score > best_score:
                    best_score = score
                    best_card = card
                block_match = block_match or match
            block.display = block_match
            any_match = any_match or block_match

        self.query_one("#empty").display = not any_match

        focused = self.focused
        if isinstance(focused, ToolCard) and not focused.display:
            if best_card is not None:
                best_card.focus()
                best_card.scroll_visible()
            else:
                self.focus_first_card()

    # ── launching ──────────────────────────────────────────────────────────
    def launch_tool(self, identifier: str) -> bool:
        """Opens a tool screen by slug, label, title, or screen name (deep-link)."""
        from automation_tools.cli.screens import SCREEN_MAP

        spec = get_tool(identifier)
        raw_label = spec.raw_label if spec is not None else identifier
        screen_cls = SCREEN_MAP.get(raw_label)
        if screen_cls is None:
            return False
        self._record_use(raw_label)
        self.push_screen(screen_cls())
        return True

    def launch_card(self, card: ToolCard) -> None:
        """Opens the tool's screen and records it in the history."""
        self.launch_tool(card.raw_label)

    # ── actions ──────────────────────────────────────────────────────────
    def action_focus_search(self) -> None:
        """Moves focus to the search box."""
        self.query_one("#search", Input).focus()

    def action_quit_app(self) -> None:
        """Exits the application."""
        self.exit(None)

    def action_handle_escape(self) -> None:
        """Clears the search, returns focus to the cards, or exits when there is nothing to undo."""
        search = self.query_one("#search", Input)
        if search.value:
            search.value = ""
            self.focus_first_card()
        elif self.focused is search:
            self.focus_first_card()
        else:
            self.exit(None)
