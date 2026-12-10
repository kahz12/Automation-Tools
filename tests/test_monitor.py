import threading

import pytest
from bs4 import BeautifulSoup

from automation_tools.core import cancel
from automation_tools.tools import monitor

SETTINGS = {"decimal_separator": ".", "thousands_separator": ",", "currency_code": "USD"}


def test_clean_price():
    assert monitor.clean_price("$ 1,234.56", SETTINGS) == 1234.56
    assert monitor.clean_price("", SETTINGS) is None
    assert monitor.clean_price("sin numero", SETTINGS) is None


def test_clean_price_european_separators():
    eu = {"decimal_separator": ",", "thousands_separator": "."}
    assert monitor.clean_price("1.234,56", eu) == 1234.56


def test_format_price():
    assert monitor.format_price(1234.5, SETTINGS) == "1,234.50 USD"


def test_extract_ml_item_id():
    url = "https://articulo.mercadolibre.com.co/MCO-886072080-bota-de-caucho"
    assert monitor.extract_ml_item_id(url) == "MCO886072080"
    assert monitor.extract_ml_item_id("https://example.com/foo") is None


def test_check_mercadolibre_meta_price():
    soup = BeautifulSoup('<meta itemprop="price" content="1234.50">', "html.parser")
    assert monitor.check_mercadolibre("https://x", soup, SETTINGS) == 1234.5


COP = {"decimal_separator": ",", "thousands_separator": ".", "currency_code": "COP"}


@pytest.mark.parametrize("html", [
    '<meta itemprop="price" content="446900">',
    '<meta itemprop="price" content="446900.00">',
    '<span class="andes-money-amount__fraction">446.900</span>',
])
def test_a_cop_price_reads_right_from_every_source(html):
    """MercadoLibre Colombia shows "$ 446.900".

    With one pair of separators for both sources, either the displayed amount
    would come out as 446.9 (a false "target reached") or a decimal schema price
    as 44690000, so the schema price is read without the display separators.
    """
    soup = BeautifulSoup(html, "html.parser")
    assert monitor.check_mercadolibre("https://x", soup, COP) == 446900.0


def test_a_malformed_schema_price_falls_back_to_the_displayed_one():
    soup = BeautifulSoup(
        '<meta itemprop="price" content="">'
        '<span class="andes-money-amount__fraction">446.900</span>', "html.parser")
    assert monitor.check_mercadolibre("https://x", soup, COP) == 446900.0


def test_check_amazon_selector():
    soup = BeautifulSoup('<span class="a-price-whole">99</span>', "html.parser")
    assert monitor.check_amazon(soup, SETTINGS) == 99.0


def test_detect_stock():
    out = BeautifulSoup("<p>Producto agotado</p>", "html.parser")
    assert monitor.detect_stock(out, 10.0) is False
    ok = BeautifulSoup("<p>En venta</p>", "html.parser")
    assert monitor.detect_stock(ok, 10.0) is True
    # No price and no out-of-stock wording: the scraper missed, nothing is known.
    assert monitor.detect_stock(ok, None) is None


class _Response:
    def __init__(self, status, content=b"", url="https://articulo.mercadolibre.com.co/MCO-123456"):
        self.status_code = status
        self.content = content
        self.url = url  # where the redirects ended


ML_PRODUCT = {"name": "Keyboard", "url": "https://articulo.mercadolibre.com.co/MCO-123456-keyboard"}


def _offline_check(monkeypatch, tmp_path, page, api_price=None):
    """check_price with the network replaced; returns the notification titles sent."""
    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "prices.db"))
    monitor.init_db()
    monkeypatch.setattr(monitor, "_throttle", lambda url: None)
    monkeypatch.setattr(monitor.requests, "get", lambda *a, **k: page)
    monkeypatch.setattr(monitor, "check_mercadolibre_api", lambda item_id, token: api_price)
    sent = []
    monkeypatch.setattr(monitor, "send_notification",
                        lambda title, message, settings: sent.append(title))
    return sent


def test_a_price_the_scraper_misses_is_not_an_out_of_stock_alert(monkeypatch, tmp_path):
    sent = _offline_check(monkeypatch, tmp_path, _Response(200, b"<p>A redesigned page</p>"))
    monitor.save_stock(ML_PRODUCT["url"], True)

    monitor.check_price(ML_PRODUCT, SETTINGS)

    assert sent == []
    assert monitor.get_last_stock(ML_PRODUCT["url"]) is True


def test_out_of_stock_wording_still_alerts(monkeypatch, tmp_path):
    sent = _offline_check(monkeypatch, tmp_path, _Response(200, b"<p>Producto agotado</p>"))
    monitor.save_stock(ML_PRODUCT["url"], True)

    monitor.check_price(ML_PRODUCT, SETTINGS)

    assert len(sent) == 1
    assert monitor.get_last_stock(ML_PRODUCT["url"]) is False


def test_the_ml_token_still_gets_the_price_when_the_page_is_blocked(monkeypatch, tmp_path):
    _offline_check(monkeypatch, tmp_path, _Response(403), api_price=75490.0)

    monitor.check_price(ML_PRODUCT, dict(SETTINGS, ml_access_token="token"))

    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) == 75490.0
    assert monitor.get_last_stock(ML_PRODUCT["url"]) is None, "stock unknown without the page"


def test_a_blocked_page_without_a_token_records_nothing(monkeypatch, tmp_path):
    _offline_check(monkeypatch, tmp_path, _Response(403), api_price=75490.0)

    monitor.check_price(ML_PRODUCT, SETTINGS)

    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) is None


def test_database_roundtrip(monkeypatch, tmp_path):
    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "hist.db"))
    monitor.init_db()
    url = "https://x/item"
    assert monitor.obtener_ultimo_precio(url) is None
    monitor.guardar_precio("Item", url, 100.0, "USD")
    monitor.guardar_precio("Item", url, 80.0, "USD")
    assert monitor.obtener_ultimo_precio(url) in (80.0, 100.0)

    assert monitor.get_last_stock(url) is None
    monitor.save_stock(url, True)
    assert monitor.get_last_stock(url) is True
    monitor.save_stock(url, False)
    assert monitor.get_last_stock(url) is False


def test_latest_price_is_stable_when_timestamps_match(monkeypatch, tmp_path):
    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "hist.db"))
    monitor.init_db()
    url = "https://x/item"
    conn = monitor.sqlite3.connect(monitor.DB_FILE)
    conn.executemany(
        "INSERT INTO historial (nombre, url, precio, moneda, fecha) VALUES (?, ?, ?, ?, ?)",
        [("Item", url, 100.0, "USD", "2026-01-01 00:00:00"),
         ("Item", url, 80.0, "USD", "2026-01-01 00:00:00")],
    )
    conn.commit()
    conn.close()

    assert monitor.obtener_ultimo_precio(url) == 80.0


def test_db_connection_closes_even_when_a_query_raises(monkeypatch, tmp_path):
    """The handle must not leak when a statement fails inside the context."""
    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "hist.db"))
    monitor.init_db()

    opened = []
    real_connect = monitor.sqlite3.connect

    def spy(*args, **kwargs):
        conn = real_connect(*args, **kwargs)
        opened.append(conn)
        return conn

    monkeypatch.setattr(monitor.sqlite3, "connect", spy)

    with pytest.raises(monitor.sqlite3.OperationalError):
        with monitor._db() as conn:
            conn.execute("SELECT * FROM no_such_table")

    assert len(opened) == 1
    # Using a closed connection is the only way to observe that it is closed.
    with pytest.raises(monitor.sqlite3.ProgrammingError):
        opened[0].execute("SELECT 1")


def test_db_rolls_back_a_write_when_the_block_raises(monkeypatch, tmp_path):
    """A half-finished round must not leave a partial row behind."""
    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "hist.db"))
    monitor.init_db()
    url = "https://x/ghost"

    with pytest.raises(RuntimeError):
        with monitor._db() as conn:
            conn.execute(
                "INSERT INTO historial (nombre, url, precio, moneda, fecha) "
                "VALUES (?, ?, ?, ?, ?)",
                ("Ghost", url, 1.0, "USD", "2026-01-01 00:00:00"),
            )
            raise RuntimeError("interrupted mid-round")

    assert monitor.obtener_ultimo_precio(url) is None


def test_send_notification_escapes_html_and_markup(monkeypatch):
    sent = {}

    def fake_send_telegram(token, chat_id, msg):
        sent["msg"] = msg

    monkeypatch.setattr(monitor, "send_telegram", fake_send_telegram)
    monitor.send_notification(
        "Alert <script>",
        "Item [/] & <b onclick=evil()>link</b>",
        {"telegram_token": "tok", "telegram_chat_id": "123"},
    )
    assert "<script>" not in sent["msg"]
    assert "&lt;script&gt;" in sent["msg"]
    assert "&amp;" in sent["msg"]


def test_continuous_monitor_stops_when_cancelled(monkeypatch):
    """The TUI has no other way to end this loop, and neither does Python's exit."""
    event = threading.Event()
    runs = []

    def one_check():
        runs.append(1)
        event.set()
        return True

    monkeypatch.setattr(monitor, "run_price_monitor_job", one_check)

    with cancel.scope(event), pytest.raises(cancel.Cancelled):
        monitor.run_continuous_monitor(60)
    assert len(runs) == 1


def test_continuous_monitor_keeps_going_until_told_otherwise(monkeypatch):
    event = threading.Event()
    runs = []

    def checks():
        runs.append(1)
        if len(runs) == 3:
            event.set()
        return True

    monkeypatch.setattr(monitor, "run_price_monitor_job", checks)

    with cancel.scope(event), pytest.raises(cancel.Cancelled):
        monitor.run_continuous_monitor(0)
    assert len(runs) == 3


def test_a_round_of_checks_stops_between_products(monkeypatch, tmp_path):
    event = threading.Event()
    seen = []

    def check_price(product, _settings):
        seen.append(product["name"])
        event.set()

    monkeypatch.setattr(monitor, "DB_FILE", str(tmp_path / "prices.db"))
    monkeypatch.setattr(monitor, "check_price", check_price)
    monkeypatch.setattr(monitor, "load_json_config", lambda: {
        "settings": {}, "products": [{"name": "first"}, {"name": "second"}],
    })

    with cancel.scope(event), pytest.raises(cancel.Cancelled):
        monitor.run_price_monitor_job()
    assert seen == ["first"]


VERIFICATION = _Response(
    200, b"<p>Verifica tu cuenta</p>",
    url="https://www.mercadolibre.com.co/gz/account-verification?go=https%3A%2F%2Farticulo",
)


def _said(capsys):
    return " ".join(capsys.readouterr().out.split())


def test_the_verification_page_is_explained_and_changes_nothing(monkeypatch, tmp_path, capsys):
    """It arrives as a 200, so only its address tells it apart from a product page."""
    sent = _offline_check(monkeypatch, tmp_path, VERIFICATION)
    monitor.save_stock(ML_PRODUCT["url"], True)

    monitor.check_price(ML_PRODUCT, SETTINGS)

    said = _said(capsys)
    assert "account verification" in said
    assert "Set ml_access_token" in said
    assert "Price not detected" not in said
    assert sent == []
    assert monitor.get_last_stock(ML_PRODUCT["url"]) is True
    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) is None


def test_a_token_that_gets_no_price_is_named_as_the_suspect(monkeypatch, tmp_path, capsys):
    _offline_check(monkeypatch, tmp_path, VERIFICATION, api_price=None)

    monitor.check_price(ML_PRODUCT, dict(SETTINGS, ml_access_token="expired"))

    assert "check that ml_access_token" in _said(capsys)


def test_the_verification_page_does_not_matter_when_the_api_answers(monkeypatch, tmp_path, capsys):
    _offline_check(monkeypatch, tmp_path, VERIFICATION, api_price=446900.0)

    monitor.check_price(ML_PRODUCT, dict(SETTINGS, ml_access_token="token"))

    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) == 446900.0
    assert "account verification" not in _said(capsys)


def test_a_refusal_from_another_store_is_still_a_plain_http_error(monkeypatch, tmp_path, capsys):
    _offline_check(monkeypatch, tmp_path, _Response(403, url="https://www.amazon.com/dp/B000"))

    monitor.check_price({"name": "Book", "url": "https://www.amazon.com/dp/B000"}, SETTINGS)

    said = _said(capsys)
    assert "HTTP 403" in said
    assert "ml_access_token" not in said


# ── check_price: failures around the page request ────────────────────────────
def _page_raises(monkeypatch, error):
    def get(*a, **k):
        raise error
    monkeypatch.setattr(monitor.requests, "get", get)


def test_a_timeout_is_reported_and_records_nothing(monkeypatch, tmp_path, capsys):
    _offline_check(monkeypatch, tmp_path, None)
    _page_raises(monkeypatch, monitor.requests.Timeout("slow"))

    monitor.check_price(ML_PRODUCT, SETTINGS)

    assert "Timeout accessing Keyboard" in _said(capsys)
    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) is None


def test_the_api_price_survives_a_page_that_cannot_be_reached(monkeypatch, tmp_path):
    _offline_check(monkeypatch, tmp_path, None, api_price=950.0)
    _page_raises(monkeypatch, monitor.requests.ConnectionError("refused"))
    monitor.save_stock(ML_PRODUCT["url"], True)

    monitor.check_price(ML_PRODUCT, dict(SETTINGS, ml_access_token="token"))

    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) == 950.0
    assert monitor.get_last_stock(ML_PRODUCT["url"]) is True, "stock unknown without the page"


def test_the_api_price_survives_a_server_error(monkeypatch, tmp_path):
    _offline_check(monkeypatch, tmp_path, _Response(500), api_price=950.0)

    monitor.check_price(ML_PRODUCT, dict(SETTINGS, ml_access_token="token"))

    assert monitor.obtener_ultimo_precio(ML_PRODUCT["url"]) == 950.0


def test_a_store_without_a_scraper_reports_no_price(monkeypatch, tmp_path, capsys):
    product = {"name": "Thing", "url": "https://shop.example/item"}
    _offline_check(monkeypatch, tmp_path, _Response(200, b"<p>$ 10</p>", url=product["url"]))

    monitor.check_price(product, SETTINGS)

    assert "Price not detected" in _said(capsys)
    assert monitor.obtener_ultimo_precio(product["url"]) is None


def test_a_scraper_that_crashes_is_reported_not_raised(monkeypatch, tmp_path, capsys):
    product = {"name": "Book", "url": "https://www.amazon.com/dp/B000"}
    _offline_check(monkeypatch, tmp_path, _Response(200, b"<p>x</p>", url=product["url"]))

    def explode(*a, **k):
        raise RuntimeError("parser exploded")
    monkeypatch.setattr(monitor, "check_amazon", explode)

    monitor.check_price(product, SETTINGS)

    assert "Error: parser exploded" in _said(capsys)
