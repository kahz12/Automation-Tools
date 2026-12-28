"""Screens for the tools that go out to the network."""
from __future__ import annotations

import os
from textual import on
from textual.app import ComposeResult
from textual.containers import Vertical
from textual.widgets import Input, Label, RadioButton, RadioSet, Select, Switch


from automation_tools.cli.screens.base import ToolScreen
from contextlib import suppress


# ── Price Monitor ──────────────────────────────────────────────────────────
class MonitorScreen(ToolScreen):
    TOOL_TITLE = "💰  Price Monitor"
    TOOL_DESC = "Track prices on MercadoLibre and Amazon"

    def compose_fields(self) -> ComposeResult:
        """Run the price check, or show where the configuration lives."""
        yield Label("Action:", classes="field-label")
        with RadioSet(id="action"):
            yield RadioButton("⚡  Run a check right now", id="rb-now", value=True)
            yield RadioButton("🔁  Start continuous monitoring", id="rb-loop")
            yield RadioButton("📈  View price history", id="rb-history")
            yield RadioButton("📝  View configuration file path", id="rb-config")
        with Vertical(id="sec-interval", classes="sub-section"):
            yield Label("Check every (minutes):", classes="field-label")
            yield Input(placeholder="60", id="interval")

    def on_mount(self) -> None:
        """Hides the sections that only apply to the other options."""
        self.query_one("#sec-interval").display = False

    @on(RadioSet.Changed, "#action")
    def _action_changed(self, e: RadioSet.Changed) -> None:
        self.query_one("#sec-interval").display = (
            (e.pressed.id if e.pressed else "") == "rb-loop"
        )

    async def action_do_run(self) -> None:
        """Runs the price monitor, or explains where to put its configuration."""
        from automation_tools.tools import monitor
        from automation_tools.core.config import config_search_paths, find_config_file
        action = self._rval(self.query_one("#action", RadioSet)) or "rb-now"
        if action == "rb-config":
            name = "productos_a_monitorear.json"

            def _show_config() -> None:
                from automation_tools.core.logger import console
                # The same lookup the monitor itself uses, so this names the
                # file it will actually read.
                cfg = find_config_file(name)
                if cfg:
                    console.print(f"[bold #22d3ee]Config file:[/] {cfg}")
                    console.print("[#22c55e]✓ Path exists on disk.[/]")
                    with suppress(OSError):
                        size = os.path.getsize(cfg)
                        console.print(f"[dim #94a3b8]Size: {size} bytes[/]")
                else:
                    console.print("[#f59e0b]⚠ No config file yet.[/] Nothing creates one for you: "
                                  "copy productos_a_monitorear.example.json to any of these:")
                    for candidate in config_search_paths(name):
                        console.print(f"  [#a78bfa]•[/] {candidate}")

            await self._run_tool(_show_config)
        elif action == "rb-loop":
            interval = self._int(self.query_one("#interval", Input), "Interval", 60, 1)
            if interval is None:
                return
            await self._run_tool(monitor.run_continuous_monitor, interval_minutes=interval)
        elif action == "rb-history":
            await self._run_tool(monitor.mostrar_historial)
        else:
            await self._run_tool(monitor.run_price_monitor_job)


# ── YouTube Downloader ─────────────────────────────────────────────────────
class YoutubeScreen(ToolScreen):
    TOOL_TITLE = "📺  YouTube Downloader"
    TOOL_DESC = "Download videos and audio in maximum quality"

    def compose_fields(self) -> ComposeResult:
        """URL, download mode and whether to fetch the whole playlist."""
        yield Label("Video or playlist URL:", classes="field-label")
        yield Input(placeholder="https://youtube.com/watch?v=...", id="url")
        yield Label("Download mode:", classes="field-label")
        with RadioSet(id="mode"):
            yield RadioButton("🎬  Video — high quality MP4", id="rb-video", value=True)
            yield RadioButton("🎵  Audio — MP3", id="rb-audio")
        yield Label("Download full playlist?", classes="field-label")
        yield Switch(id="playlist", value=False)
        yield Label("Resume interrupted downloads and skip finished ones?",
                    classes="field-label")
        yield Switch(id="resume", value=True)

    async def action_do_run(self) -> None:
        """Validates the URL and downloads the video, audio or playlist."""
        from automation_tools.tools import youtube_downloader
        url = self._ival(self.query_one("#url", Input))
        if not url:
            self._err("URL is required.")
            return
        clean_url = youtube_downloader.normalize_youtube_url(url)
        if not clean_url:
            self._err("That is not a valid http(s) link.")
            return
        mode_map = {"rb-video": "video", "rb-audio": "audio"}
        mode = mode_map.get(self._rval(self.query_one("#mode", RadioSet)) or "rb-video", "video")
        playlist = self._bval(self.query_one("#playlist", Switch))
        await self._run_tool(youtube_downloader.run_youtube_downloader,
                             url=clean_url, mode=mode, playlist=playlist,
                             resume=self._bval(self.query_one("#resume", Switch)))


# ── Instagram Downloader ───────────────────────────────────────────────────
class InstagramScreen(ToolScreen):
    TOOL_TITLE = "📸  Instagram Downloader"
    TOOL_DESC = "Download photos, videos and reels from posts, profiles and stories"

    def compose_fields(self) -> ComposeResult:
        """Link or username, what to download, post limit and cookies file."""
        from automation_tools.core.config import get_env_var
        from automation_tools.tools.instagram_downloader import BROWSERS, COOKIES_ENV

        yield Label("Post, reel, profile or stories link — or a @username:",
                    classes="field-label")
        yield Input(placeholder="https://www.instagram.com/p/...", id="url")
        yield Label("What to download:", classes="field-label")
        with RadioSet(id="media"):
            yield RadioButton("🖼️  Photos and videos", id="rb-all", value=True)
            yield RadioButton("📷  Photos only", id="rb-images")
            yield RadioButton("🎬  Videos only", id="rb-videos")
        yield Label("Profiles only — newest posts to fetch (empty = all):",
                    classes="field-label")
        yield Input(placeholder="e.g. 20", id="limit", type="integer")
        yield Label("Cookies file, for stories, highlights and private accounts "
                    "(optional):", classes="field-label")
        # Prefilled from INSTAGRAM_COOKIES; clearing it means no login.
        yield Input(value=get_env_var(COOKIES_ENV, "") or "",
                    placeholder="~/instagram_cookies.txt", id="cookies")
        yield Label("Or read the login from a browser instead (computers only):",
                    classes="field-label")
        yield Select([("No browser", "")] + [(name.capitalize(), name) for name in BROWSERS],
                     value="", allow_blank=False, id="browser")
        yield Label("Output folder (optional):", classes="field-label")
        yield Input(placeholder="default: Downloads/Instagram", id="out-dir")

    async def action_do_run(self) -> None:
        """Validates the link and downloads the requested media."""
        from automation_tools.tools import instagram_downloader
        url = self._ival(self.query_one("#url", Input))
        if not url:
            self._err("A link or @username is required.")
            return
        if not instagram_downloader.classify_url(url)[0]:
            self._err("That is not an Instagram link or username.")
            return
        limit_text = self._ival(self.query_one("#limit", Input))
        limit = None
        if limit_text:
            try:
                limit = int(limit_text)
            except ValueError:
                limit = 0
            if limit < 1:
                self._err("The post limit must be a whole number of 1 or more.")
                return
        browser = str(self.query_one("#browser", Select).value) or None
        # "Instead": the cookies field is prefilled from INSTAGRAM_COOKIES, and
        # picking a browser should not quietly send both logins.
        cookies = None if browser else (self._pval(self.query_one("#cookies", Input)) or None)
        if cookies and not os.path.isfile(cookies):
            self._err(f"Cookies file not found: {cookies}")
            return
        media_map = {"rb-all": "all", "rb-images": "images", "rb-videos": "videos"}
        media = media_map.get(self._rval(self.query_one("#media", RadioSet)) or "rb-all", "all")
        await self._run_tool(instagram_downloader.run_instagram_downloader,
                             url=url, media=media, limit=limit, cookies=cookies,
                             browser=browser,
                             output_dir=self._pval(self.query_one("#out-dir", Input)) or None)


# ── Web Clipper ────────────────────────────────────────────────────────────
class WebClipperScreen(ToolScreen):
    TOOL_TITLE = "📰  Web Clipper"
    TOOL_DESC = "Save a web page's main article as clean Markdown or text"

    def compose_fields(self) -> ComposeResult:
        """URL, output format, saving and image options."""
        yield Label("Page URL:", classes="field-label")
        yield Input(placeholder="https://example.com/article", id="url")
        yield Label("Output format:", classes="field-label")
        with RadioSet(id="fmt"):
            yield RadioButton("📝  Markdown", id="rb-md", value=True)
            yield RadioButton("📄  Plain text", id="rb-txt")
        with Vertical(id="sec-img", classes="sub-section"):
            yield Label("Include images? (Markdown only)", classes="field-label")
            yield Switch(id="images", value=True)
        yield Label("Save to a file?", classes="field-label")
        yield Switch(id="save", value=True)
        with Vertical(id="sec-out", classes="sub-section"):
            yield Label("Output path (leave empty for auto-name):", classes="field-label")
            yield Input(placeholder="article.md", id="out-path")
        yield Label("Network timeout (seconds):", classes="field-label")
        yield Input(placeholder="20", id="timeout")

    @on(RadioSet.Changed, "#fmt")
    def _fmt_changed(self, e: RadioSet.Changed) -> None:
        self.query_one("#sec-img").display = (
            (e.pressed.id if e.pressed else "rb-md") == "rb-md"
        )

    @on(Switch.Changed, "#save")
    def _save_changed(self, e: Switch.Changed) -> None:
        self.query_one("#sec-out").display = e.value

    async def action_do_run(self) -> None:
        """Validates the URL and saves the page's main article."""
        from automation_tools.tools import web_clipper
        url = self._ival(self.query_one("#url", Input))
        if not url:
            self._err("A page URL is required.")
            return
        fmt = "markdown" if (self._rval(self.query_one("#fmt", RadioSet)) or "rb-md") == "rb-md" else "text"
        include_images = self._bval(self.query_one("#images", Switch))
        save = self._bval(self.query_one("#save", Switch))
        timeout = self._int(self.query_one("#timeout", Input), "Timeout", 20, 1)
        if timeout is None:
            return
        # The path field only hides when saving is switched off, and it keeps
        # its value, so a path typed before that must not reach the tool.
        out_path = (self._pval(self.query_one("#out-path", Input)) or None) if save else None
        await self._run_tool(
            web_clipper.run_web_clipper,
            url=url, out_path=out_path, fmt=fmt,
            include_images=include_images, save=save, timeout=timeout,
        )


