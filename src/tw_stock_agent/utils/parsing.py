"""Safe parsing utilities for TWSE/TPEx ROC dates, numeric strings, and Taiwan stock fees."""

from __future__ import annotations

import re
from datetime import datetime
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")

_MISSING_TOKENS = {"", "-", "--", "---", "----", "N/A", "NA", "null", "None", "除權息", "無"}


def now_taipei() -> datetime:
    return datetime.now(TAIPEI_TZ)


def parse_float(value: object) -> float | None:
    """Safely parse TWSE/TPEx numeric string without turning missing markers into 0.0."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "").replace("+", "").replace("%", "")
    if text in _MISSING_TOKENS:
        return None
    # Handle HTML/marker artifacts like "X0.00" or trailing spaces
    if text.startswith("X"):
        text = text[1:].strip()
    try:
        return float(text)
    except ValueError:
        return None


def parse_int(value: object) -> int | None:
    num = parse_float(value)
    if num is None:
        return None
    return int(round(num))


def parse_roc_date(value: object) -> str | None:
    """Convert ROC date formats ('1151130', '115/11/30', '20261130', '2026-11-30') to 'YYYY-MM-DD'."""
    if value is None:
        return None
    text = str(value).strip()
    if not text or text in _MISSING_TOKENS:
        return None

    # Already ISO-like YYYY-MM-DD
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text):
        return text

    # Gregorian YYYYMMDD
    if re.fullmatch(r"\d{8}", text):
        return f"{text[0:4]}-{text[4:6]}-{text[6:8]}"

    # ROC with slashes: 115/11/30
    m = re.fullmatch(r"(\d{2,3})/(\d{1,2})/(\d{1,2})", text)
    if m:
        year = int(m.group(1)) + 1911
        return f"{year:04d}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"

    # ROC 7 digits: 1151130 or 6 digits: 991130
    digits = re.sub(r"\D", "", text)
    if len(digits) == 7:
        year = int(digits[:3]) + 1911
        return f"{year:04d}-{digits[3:5]}-{digits[5:7]}"
    if len(digits) == 6:
        year = int(digits[:2]) + 1911
        return f"{year:04d}-{digits[2:4]}-{digits[4:6]}"
    return None


def parse_roc_year_month(value: object) -> str | None:
    """Convert ROC year-month ('11510', '115/10') to 'YYYY-MM'."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None
    m = re.fullmatch(r"(\d{2,3})/(\d{1,2})", text)
    if m:
        return f"{int(m.group(1)) + 1911:04d}-{int(m.group(2)):02d}"
    digits = re.sub(r"\D", "", text)
    if len(digits) == 5:
        return f"{int(digits[:3]) + 1911:04d}-{digits[3:5]}"
    if len(digits) == 6:
        return f"{digits[:4]}-{digits[4:6]}"
    return None


def is_common_stock_code(code: str) -> bool:
    """Filter standard 4-digit TW stocks and common stock ETFs (0050/00878), excluding warrants and suffix ETFs."""
    c = code.strip()
    if re.fullmatch(r"[1-9]\d{3}", c):
        return True
    # Popular stock ETFs like 0050, 0056, 00878, 00919
    if re.fullmatch(r"00\d{2,3}", c):
        return True
    return False


def is_tw_etf(code: str) -> bool:
    return bool(re.fullmatch(r"00\d{2,4}[A-Z]?", code.strip().upper()))


def is_us_symbol(code: str) -> bool:
    return bool(re.fullmatch(r"[A-Za-z]{1,6}(?:[.-][A-Za-z]{1,2})?", code.strip()))


def estimate_tw_sell_net_pnl_pct(
    avg_cost: float,
    current_price: float,
    fee_discount: float = 0.6,
    tax_rate: float = 0.003,
) -> float | None:
    """Estimate net unrealized PnL % after TW buy/sell commission (0.1425%) and sell tax (0.3%)."""
    if avg_cost <= 0 or current_price <= 0:
        return None
    buy_cost = avg_cost * (1.0 + 0.001425 * fee_discount)
    sell_proceeds = current_price * (1.0 - 0.001425 * fee_discount - tax_rate)
    return ((sell_proceeds - buy_cost) / buy_cost) * 100.0


def fmt_num(value: float | None, decimals: int = 2, suffix: str = "") -> str:
    if value is None:
        return "N/A"
    return f"{value:,.{decimals}f}{suffix}"


def fmt_signed(value: float | None, decimals: int = 2, suffix: str = "") -> str:
    if value is None:
        return "N/A"
    sign = "+" if value > 0 else ""
    return f"{sign}{value:,.{decimals}f}{suffix}"
