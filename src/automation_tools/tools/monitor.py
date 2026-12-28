from contextlib import contextmanager
from datetime import datetime
import html
import json
import os
import random
import re
import sqlite3
import time
from typing import Any, Dict, Iterator, Optional
from urllib.parse import urlparse

from rich.markup import escape

from automation_tools.core import cancel, net
from automation_tools.core.cli import ArgumentParser, int_range, run_cli
from automation_tools.core.config import (
    config_search_paths,
    find_config_file,
    load_json_config,
    state_path,
)
from automation_tools.core.logger import console, get_logger, print_error, print_success, print_warning
from automation_tools.core.registry import missing_extra_message
from automation_tools.core.result import ToolResult, record_result

try:
    import requests
    from bs4 import BeautifulSoup
    HAS_WEB_DEPS = True
except ImportError:
    requests = None  # type: ignore[assignment]
    BeautifulSoup = Any  # type: ignore[misc,assignment]
    HAS_WEB_DEPS = False

logger = get_logger()

# ─── Paths (resolved lazily so importing monitor touches nothing on disk) ───
DB_FILE: Optional[str] = None


def _db_file() -> str:
    return DB_FILE or state_path("historial_precios.db")


def _host_matches(url: str, keyword: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return keyword in host

# ─── Rate limiting by domain ───
# Minimum time between requests to the same host (seconds).
MIN_INTERVAL_PER_HOST = 3.5
_LAST_REQUEST: Dict[str, float] = {}


def _throttle(url: str) -> None:
    """Sleeps as needed to keep MIN_INTERVAL_PER_HOST seconds between hits on the same host."""
    host = urlparse(url).netloc.lower()
    now = time.monotonic()
    last = _LAST_REQUEST.get(host, 0.0)
    wait = MIN_INTERVAL_PER_HOST - (now - last)
    if wait > 0:
        cancel.sleep(wait + random.uniform(0.1, 0.5))  # nosec B311 - retry jitter, not security
    _LAST_REQUEST[host] = time.monotonic()

# ─── User-Agents for rotation ───
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3 Safari/605.1.15",
]

# ─── Database (SQLite) ───

@contextmanager
def _db() -> Iterator[sqlite3.Connection]:
    """Opens the price database, committing on success and always closing it.

    `sqlite3.connect` is itself a context manager, but it only wraps the
    transaction: it commits or rolls back and leaves the connection open, so
    `with sqlite3.connect(...)` alone does not close anything. Closing by hand
    after a query would leak the handle whenever that query raised, and on a
    long-running `--interval` monitor leaked handles accumulate for as long as
    the process lives. The `finally` here closes it on every path.

    Reads commit too. That is a no-op when no write is pending, and it keeps
    every caller down to one line.
    """
    conn = sqlite3.connect(_db_file())
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db() -> None:
    """Initializes the database and creates the tables if they do not exist.
    """
    with _db() as conn:
        # Price history table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS historial (
                id          INTEGER PRIMARY KEY AUTOINCREMENT,
                nombre      TEXT    NOT NULL,
                url         TEXT    NOT NULL,
                precio      REAL    NOT NULL,
                moneda      TEXT,
                fecha       TEXT    NOT NULL
            )
        """)
        # Stock status table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS stock (
                url         TEXT    PRIMARY KEY,
                disponible  INTEGER NOT NULL,
                fecha       TEXT    NOT NULL
            )
        """)
        # Price lookups are always by URL and newest timestamp.  Without this
        # index each monitoring round scans the complete history table per product.
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_historial_url_fecha "
            "ON historial (url, fecha DESC, id DESC)"
        )


def get_last_stock(url: str) -> Optional[bool]:
    """Last known stock state for `url`. None when there is no record yet."""
    with _db() as conn:
        row = conn.execute("SELECT disponible FROM stock WHERE url = ?", (url,)).fetchone()
    return bool(row[0]) if row else None


def save_stock(url: str, available: bool) -> None:
    """Records the current stock state for `url`."""
    with _db() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO stock (url, disponible, fecha) VALUES (?, ?, ?)",
            (url, 1 if available else 0, datetime.now().strftime("%Y-%m-%d %H:%M:%S")),
        )


def guardar_precio(nombre: str, url: str, precio: float, moneda: str) -> None:
    """Saves a price reading into the history table."""
    with _db() as conn:
        conn.execute(
            "INSERT INTO historial (nombre, url, precio, moneda, fecha) VALUES (?, ?, ?, ?, ?)",
            (nombre, url, precio, moneda, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
        )
    logger.info(f"Price saved: {nombre} → {precio} {moneda}")


def obtener_ultimo_precio(url: str) -> Optional[float]:
    """Most recent price recorded for `url`, or None."""
    with _db() as conn:
        row = conn.execute(
            "SELECT precio FROM historial WHERE url = ? "
            "ORDER BY fecha DESC, id DESC LIMIT 1",
            (url,)
        ).fetchone()
    return row[0] if row else None


def mostrar_historial() -> None:
    """Prints the complete price history (last 50 entries) to the console.
    """
    init_db()
    with _db() as conn:
        rows = conn.execute(
            "SELECT nombre, precio, moneda, fecha FROM historial ORDER BY fecha DESC LIMIT 50"
        ).fetchall()

    if not rows:
        print_warning("No history recorded yet.")
        return

    console.print(f"\n[cyan]{'─'*60}[/cyan]")
    console.print(f"[bold]{'PRODUCT':<25} {'PRICE':>12}  {'DATE'}[/bold]")
    console.print(f"[cyan]{'─'*60}[/cyan]")
    for nombre, precio, moneda, fecha in rows:
        precio_str = f"{precio:.2f} {moneda or ''}"
        console.print(f"{nombre:<25} {precio_str:>12}  {fecha}")
    console.print(f"[cyan]{'─'*60}[/cyan]\n")


# ─── Notifications (Telegram) ───

def send_telegram(token: str, chat_id: str, message: str) -> None:
    """Sends an HTML message through the Telegram Bot API."""
    if not token or not chat_id or not HAS_WEB_DEPS:
        return
    try:
        url = f"https://api.telegram.org/bot{token}/sendMessage"
        cancel.interruptible(
            lambda: requests.post(
                url,
                json={"chat_id": chat_id, "text": message, "parse_mode": "HTML"},
                timeout=10,
            )
        )
        logger.info(f"Telegram sent: {message[:60]}...")
    except requests.RequestException as e:
        logger.error(f"Telegram error: {e}")


def send_notification(title: str, message: str, settings: Dict[str, Any]) -> None:
    """Prints the notification and, if `settings` has Telegram credentials, sends it too."""
    full_msg = f"<b>{html.escape(str(title))}</b>\n{html.escape(str(message))}"
    console.print(f"\n[bold yellow]🔔 {escape(str(title))}:[/bold yellow] {escape(str(message))}")

    token   = settings.get("telegram_token", "")
    chat_id = settings.get("telegram_chat_id", "")
    send_telegram(token, chat_id, full_msg)


# ─── Price Utilities ───

def clean_price(price_str: str, settings: Dict[str, Any]) -> Optional[float]:
    """Parses a raw positive price string into a float, honouring ``settings`` separators.

    Rejects leading negative signs (e.g. discount badges like ``"-15%"``) and
    extracts the first price value from ranges (e.g. ``"$19.99 - $29.99"``).
    """
    if not price_str:
        return None
    stripped = price_str.strip()
    if re.match(r"^[-−]\s*\d", stripped):
        return None
    dec_sep = settings.get("decimal_separator", ".")
    tho_sep = settings.get("thousands_separator", ",")
    pattern = (
        r"\d+(?:" + re.escape(tho_sep) + r"\d{3})*(?:" + re.escape(dec_sep) + r"\d+)?"
        r"|\d+(?:" + re.escape(dec_sep) + r"\d+)?"
    )
    match = re.search(pattern, stripped)
    if not match:
        return None
    clean = match.group(0).replace(tho_sep, "").replace(dec_sep, ".")
    try:
        value = float(clean)
    except ValueError:
        return None
    return value if value > 0 else None


def format_price(value: float, settings: Dict[str, Any]) -> str:
    """Formats a numeric price value into a string with the currency code.
    """
    currency = settings.get("currency_code", "$")
    return f"{value:,.2f} {currency}"


def get_headers() -> Dict[str, str]:
    """Returns HTTP headers with a random User-Agent to help avoid anti-scraping blocks.
    """
    return {
        "User-Agent": random.choice(USER_AGENTS),  # nosec B311 - User-Agent rotation, not security
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
        "Accept-Language": "es-CO,es;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, deflate, br",
        "Connection": "keep-alive",
        "DNT": "1",
    }


# ─── Scrapers ───

def check_mercadolibre_api(item_id: str, access_token: str) -> Optional[float]:
    """Asks the official MercadoLibre API for an item's price."""
    try:
        headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
        url = f"https://api.mercadolibre.com/items/{item_id}"
        r = requests.get(url, headers=headers, timeout=10)
        if r.status_code == 200:
            data = r.json()
            price = data.get("price") or data.get("sale_price", {}).get("amount")
            return float(price) if price else None
    except (requests.RequestException, ValueError, TypeError, AttributeError) as e:  # network or unexpected payload
        logger.warning(f"ML API failed for {item_id}: {e}")
    return None


def extract_ml_item_id(url: str) -> Optional[str]:
    """Extracts the item ID from a MercadoLibre URL.

    Every site prefix, not just MCO: MLA (Argentina), MLB (Brazil), MLC
    (Chile), MLM (Mexico), MLU, MLV, MPE. A country whose prefix is not
    matched gets no item id, so it silently skips the official API and falls
    through to scraping even with a token configured. The dash is optional
    because /p/ URLs write the id without one.
    """
    match = re.search(r"/((?:ML|MC|MP)[A-Z]-?\d+)", url, re.IGNORECASE)
    return match.group(1).replace("-", "") if match else None


def check_mercadolibre(url: str, soup: BeautifulSoup, settings: Dict[str, Any], access_token: str = "") -> Optional[float]:  # nosec B107 - empty means no token
    """Scrapes or API-queries MercadoLibre for a product price.
    """
    item_id = extract_ml_item_id(url)
    if item_id and access_token:
        price = check_mercadolibre_api(item_id, access_token)
        if price:
            logger.info(f"ML price via API: {price}")
            return price

    # The schema.org price is machine-readable: digits with '.' for decimals
    # and no thousands separator, whatever the page shows. Reading it with the
    # display separators would make one of the two sources wrong for any
    # currency that writes thousands with '.': COP shows "$ 446.900", and
    # settings that read that correctly would turn content="446900.00" into
    # 44690000.
    meta = soup.find("meta", {"itemprop": "price"})
    if meta is not None:
        price = _schema_price(str(meta.get("content") or ""))
        if price:
            return price

    # Displayed amounts, written the way the store's country writes numbers.
    for css_class in ("andes-money-amount__fraction", "price-tag-fraction"):
        el = soup.find("span", {"class": css_class})
        if el:
            price = clean_price(el.text, settings)
            if price:
                return price
    return None


def _schema_price(raw: str) -> Optional[float]:
    """A schema.org price ("446900", "1234.50"), or None if it is not one."""
    try:
        value = float(raw.strip())
    except ValueError:
        return None
    return value if value > 0 else None


def check_amazon(soup: BeautifulSoup, settings: Dict[str, Any]) -> Optional[float]:
    """Scrapes Amazon for a product price, preserving cents whenever available."""
    # Prefer complete price strings (.a-offscreen / priceblock) before falling
    # back to split whole+fraction elements so "$99.99" is not truncated to 99.0.
    selectors = [
        "span[data-a-color='price'] .a-offscreen",
        ".a-price .a-offscreen",
        ".a-offscreen",
        "#priceblock_ourprice",
        "#priceblock_dealprice",
    ]
    for selector in selectors:
        el = soup.select_one(selector)
        if el:
            price = clean_price(el.text, settings)
            if price:
                return price

    whole = soup.select_one("span.a-price-whole")
    if whole:
        raw = whole.text.strip().rstrip(".,")
        frac = soup.select_one("span.a-price-fraction")
        dec_sep = settings.get("decimal_separator", ".")
        if frac and frac.text.strip().isdigit():
            raw = f"{raw}{dec_sep}{frac.text.strip()}"
        price = clean_price(raw, settings)
        if price:
            return price
    return None


# ─── Alert Logic ───

def evaluar_alertas(product: Dict[str, Any], precio_actual: float, settings: Dict[str, Any],
                    precio_anterior: Optional[float] = None) -> None:
    """Evaluates if current price triggers any target price or price drop alerts.

    `precio_anterior` is the reading from before this round, and the caller has
    to fetch it *before* saving the new one. Looking it up in here would read
    back the row that had just been inserted, so every drop would come out as
    0% and the alert_drop_percent notification could never fire.
    """
    nombre       = product.get("name", "Product")
    url          = product.get("url", "")
    target_price = product.get("target_price")
    alert_drop   = product.get("alert_drop_percent")
    
    precio_fmt = format_price(precio_actual, settings)

    # Check for target price
    if target_price and precio_actual <= target_price:
        target_fmt = format_price(target_price, settings)
        send_notification(
            "🎯 Target price reached!",
            f"{nombre}\nCurrent price: {precio_fmt}\nTarget: {target_fmt}\n🔗 {url}",
            settings,
        )

    # Check for price drop percentage
    if alert_drop:
        ultimo = precio_anterior
        if ultimo and ultimo > 0:
            variacion = ((ultimo - precio_actual) / ultimo) * 100
            if variacion >= alert_drop:
                send_notification(
                    f"📉 Price dropped by {variacion:.1f}%",
                    f"{nombre}\nBefore: {format_price(ultimo, settings)}\nNow: {precio_fmt}\n🔗 {url}",
                    settings,
                )
            elif variacion < 0:
                logger.info(f"{nombre} increased by {abs(variacion):.1f}% → {precio_fmt}")


# ─── Main Check Logic ───

def detect_stock(soup: BeautifulSoup, price: Optional[float]) -> Optional[bool]:
    """Heuristic stock state: False on out-of-stock wording, True when there is a price.

    Checks dedicated availability containers first so customer reviews or
    related-product carousels mentioning "out of stock" do not cause false alerts.
    """
    signals_out = (
        "out of stock", "sin stock", "agotado", "no disponible",
        "currently unavailable", "producto no disponible", "sin existencias",
    )
    focused = soup.select(
        "#availability, .ui-pdp-stock-information, .ui-pdp-buybox, "
        "[id*='availability'], [class*='stock-status'], [class*='availability']"
    )
    if focused:
        focused_text = " ".join(node.get_text(" ", strip=True).lower() for node in focused)
        if any(s in focused_text for s in signals_out):
            return False
        if price is not None:
            return True

    # Fallback when the page has no standard availability container: exclude
    # noisy sections (reviews, related items, footer/nav) before scanning text.
    noise_selectors = (
        "nav", "footer", "script", "style",
        "[id*='review']", "[class*='review']",
        "[id*='related']", "[class*='related']",
        "[class*='carousel']", "[class*='recommend']",
    )
    noisy_ids = {id(node) for sel in noise_selectors for node in soup.select(sel)}
    parts: list[str] = []
    for text_node in soup.find_all(string=True):
        parent = getattr(text_node, "parent", None)
        skip = False
        while parent is not None:
            if id(parent) in noisy_ids:
                skip = True
                break
            parent = getattr(parent, "parent", None)
        if not skip:
            parts.append(str(text_node))
    page_text = " ".join(parts).lower()
    if any(s in page_text for s in signals_out):
        return False
    return True if price is not None else None


def evaluar_stock(product: Dict[str, Any], disponible: bool, settings: Dict[str, Any]) -> None:
    """Notifies about stock changes (In Stock ↔ Out of Stock) and persists the state.
    """
    url = product.get("url", "")
    nombre = product.get("name", "Product")
    anterior = get_last_stock(url)
    if anterior is None:
        save_stock(url, disponible)
        return
    if anterior != disponible:
        if disponible:
            send_notification(
                "🟢 Back in stock!",
                f"{nombre}\n🔗 {url}",
                settings,
            )
        else:
            send_notification(
                "🔴 Out of stock",
                f"{nombre}\n🔗 {url}",
                settings,
            )
        save_stock(url, disponible)


# Where MercadoLibre sends automated requests it will not serve. The answer is
# a 200 that is not the product, so only its address gives it away; without
# this check all the monitor could say is "Price not detected".
_ML_VERIFICATION_PATH = "/gz/account-verification"


def _ml_block_reason(url: str, response: Any) -> Optional[str]:
    """Why MercadoLibre refused to show the product, or None if it did not."""
    if not _host_matches(url, "mercadolibre"):
        return None
    if _ML_VERIFICATION_PATH in (response.url or ""):
        return "asked for an account verification instead of showing the product"
    if response.status_code in (403, 429):
        return f"refused the request (HTTP {response.status_code})"
    return None


def _explain_ml_block(nombre: str, reason: str, has_token: bool) -> None:
    """Says why there is no price, and what the user can do about it."""
    console.print(f"     [yellow]⚠️  MercadoLibre {reason}.[/yellow]")
    if has_token:
        hint = ("Its API did not return a price either: check that ml_access_token "
                "in productos_a_monitorear.json is valid and not expired.")
    else:
        hint = ("It does this to automated requests from many connections. Set "
                "ml_access_token in productos_a_monitorear.json and prices come from "
                "its API instead (see the user guide, Price monitor).")
    console.print(f"     [dim]{hint}[/dim]")
    logger.warning(f"{nombre}: MercadoLibre {reason}")


class _NoPrice(Exception):
    """The product page gave no price and why has already been reported."""


def _api_price(url: str, access_token: str) -> Optional[float]:
    """MercadoLibre's API price, when there is a token for it; None otherwise."""
    item_id = extract_ml_item_id(url) if _host_matches(url, "mercadolibre") else None
    if not (item_id and access_token):
        return None
    price = cancel.interruptible(lambda: check_mercadolibre_api(item_id, access_token))
    if price:
        logger.info(f"ML price via API: {price}")
    return price


def _product_page(url: str, nombre: str, price: Optional[float],
                  has_token: bool) -> Optional[BeautifulSoup]:
    """The product page, parsed, or None when it cannot tell anything more.

    Enforces SSRF validation and bounded response size before parsing HTML.
    """
    net.validate_public_url(url)
    try:
        response = cancel.interruptible(
            lambda: requests.get(url, headers=get_headers(), timeout=15, stream=True)
        )
    except requests.RequestException:
        if price is None:
            raise
        return None  # the API already gave the price; the page was only for stock

    final_url = getattr(response, "url", None)
    if isinstance(final_url, str) and final_url:
        net.validate_public_url(final_url)

    blocked = _ml_block_reason(url, response)
    if blocked:
        if price is None:
            _explain_ml_block(nombre, blocked, has_token=has_token)
            raise _NoPrice
        # The API gave the price; the page would only have told the stock.
        logger.info(f"{nombre}: MercadoLibre {blocked}; stock not checked")
        return None
    if response.status_code == 200:
        raw = net.read_bounded_bytes(response)
        close = getattr(response, "close", None)
        if callable(close):
            close()
        return BeautifulSoup(raw, "html.parser")
    if price is None:
        console.print(f"     [yellow]⚠️  HTTP {response.status_code}[/yellow]")
        logger.warning(f"{nombre}: HTTP {response.status_code}")
        raise _NoPrice
    return None


def _scraped_price(url: str, soup: BeautifulSoup, settings: Dict[str, Any]) -> Optional[float]:
    """The price read off the page by the scraper for its store, if there is one."""
    if _host_matches(url, "mercadolibre"):
        return check_mercadolibre(url, soup, settings)
    if _host_matches(url, "amazon"):
        return check_amazon(soup, settings)
    return None


def check_price(product: Dict[str, Any], settings: Dict[str, Any]) -> None:
    """Fetches the URL, scrapes the price, and triggers alerts/stock checks.
    """
    url    = product.get("url", "")
    nombre = product.get("name", "Product")
    moneda = settings.get("currency_code", "$")
    access_token = settings.get("ml_access_token", "")

    console.print(f"  [dim]🔍 Checking:[/dim] {nombre}...")

    try:
        price = _api_price(url, access_token)
        _throttle(url)
        soup = _product_page(url, nombre, price, has_token=bool(access_token))

        # The page's scraper only runs when the API, if any, gave no price.
        if price is None and soup is not None:
            price = _scraped_price(url, soup, settings)

        # Unknown stock (no page, or no price and no out-of-stock wording)
        # leaves the stored state alone rather than flipping it.
        disponible = detect_stock(soup, price) if soup is not None else None
        if disponible is not None:
            evaluar_stock(product, disponible, settings)

        if price is None:
            if disponible is False:
                console.print("     [yellow]🚫 Product not available[/yellow]")
            else:
                console.print("     [red]❌ Price not detected.[/red]")
            logger.warning(f"{nombre}: price not detected at {url}")
            return

        console.print(f"     [green]💰 Price:[/green] {format_price(price, settings)}")

        anterior = obtener_ultimo_precio(url)
        guardar_precio(nombre, url, price, moneda)
        evaluar_alertas(product, price, settings, precio_anterior=anterior)

    except _NoPrice:
        return  # nothing more to check; the reason is already on screen and in the log
    except requests.Timeout:
        console.print(f"     [red]⏱️  Timeout accessing {nombre}[/red]")
        logger.error(f"{nombre}: timeout")
    # Boundary: one product's site failing in any way must not stop the rest of the run.
    except Exception as e:
        console.print(f"     [red]❌ Error:[/red] {e}")
        logger.error(f"{nombre}: {e}")


def _load_monitor_config(config_path: Optional[str] = None) -> Dict[str, Any]:
    """Loads products/settings from an explicit ``config_path`` or the default search paths."""
    if not config_path:
        return load_json_config()
    try:
        with open(config_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            print_error(f"Config file '{config_path}' must contain a JSON object.")
            return {}
        return data
    except (OSError, ValueError) as exc:
        print_error(f"Could not read config file '{config_path}': {exc}")
        return {}


def show_config_path(config_path: Optional[str] = None) -> bool:
    """Prints the active price-monitor configuration file path (or search locations)."""
    name = "productos_a_monitorear.json"
    if config_path:
        exists = os.path.isfile(config_path)
        console.print(f"[bold #22d3ee]Config file:[/] {config_path}")
        if exists:
            console.print("[#22c55e]✓ Path exists on disk.[/]")
        else:
            print_warning(f"Config file '{config_path}' does not exist.")
        record_result(ToolResult(
            ok=exists,
            data={"config_path": config_path, "exists": exists},
            files=[config_path] if exists else [],
        ))
        return exists

    cfg = find_config_file(name)
    if cfg:
        console.print(f"[bold #22d3ee]Config file:[/] {cfg}")
        console.print("[#22c55e]✓ Path exists on disk.[/]")
        record_result(ToolResult(ok=True, data={"config_path": cfg, "exists": True}, files=[cfg]))
        return True

    candidates = config_search_paths(name)
    print_warning("No config file found yet. Copy productos_a_monitorear.example.json to one of:")
    for candidate in candidates:
        console.print(f"  • {candidate}")
    record_result(ToolResult(
        ok=True,
        data={"config_path": None, "exists": False, "search_paths": candidates},
    ))
    return True


def run_price_monitor_job(config_path: Optional[str] = None) -> bool:
    """Executes a single round of price monitoring for all configured products."""
    if not HAS_WEB_DEPS:
        print_error(missing_extra_message("web", "requests/beautifulsoup4"))
        return False

    init_db()

    console.print(f"\n[cyan]{'═'*50}[/cyan]")
    console.print(f"  [bold]Check round:[/bold] {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    console.print(f"[cyan]{'═'*50}[/cyan]")

    data     = _load_monitor_config(config_path)
    products = data.get("products", [])
    settings = data.get("settings", {})

    if not products:
        target = config_path or "productos_a_monitorear.json"
        print_warning(f"No products configured in {target}")
        return False

    for product in products:
        cancel.check()
        check_price(product, settings)

    print_success(f"Check complete — {len(products)} product(s)\n")
    record_result(ToolResult(ok=True, data={"products_checked": len(products)}))
    return True


def run_continuous_monitor(
    interval_minutes: int = 60,
    config_path: Optional[str] = None,
) -> int:
    """Runs the monitor in a continuous loop at the specified interval.

    The loop never ends by itself, so the wait between rounds has to be a
    cancellation point: without one the TUI could neither leave this screen nor
    let the process exit.
    """
    console.print(f"[bold green]🟢 Monitor started.[/bold green] Checking every {interval_minutes} minute(s)...")
    call_job = (
        (lambda: run_price_monitor_job(config_path=config_path))
        if config_path
        else run_price_monitor_job
    )
    try:
        call_job()
        while True:
            cancel.sleep(interval_minutes * 60)
            call_job()
    except KeyboardInterrupt:
        console.print("\n[yellow]Monitor stopped by user.[/yellow]")
        return 130


def main() -> None:
    """Main entry point for the price monitor CLI."""
    parser = ArgumentParser(description="Price Monitor v2.0")
    parser.add_argument("--now",       action="store_true", help="Run an immediate check")
    parser.add_argument("--historial", action="store_true", help="View price history")
    parser.add_argument("--interval",  type=int_range(1), default=60, help="Interval in minutes (default: 60)")
    parser.add_argument(
        "--config", nargs="?", const="__SHOW__", default=None, metavar="PATH",
        help="Show resolved config path (without argument) or load products from PATH",
    )
    args = parser.parse_args()

    def _run() -> Any:
        if args.config == "__SHOW__":
            return show_config_path()
        if args.historial:
            return mostrar_historial()
        if args.now:
            return run_price_monitor_job(config_path=args.config)
        return run_continuous_monitor(args.interval, config_path=args.config)

    run_cli(_run)

if __name__ == "__main__":
    main()
