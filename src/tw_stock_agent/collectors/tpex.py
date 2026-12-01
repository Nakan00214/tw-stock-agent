"""Taipei Exchange (TPEx / OTC) OpenAPI collector."""

from __future__ import annotations

from typing import Any

from tw_stock_agent.models import MarketQuote
from tw_stock_agent.utils.http import HttpClient
from tw_stock_agent.utils.parsing import (
    now_taipei,
    parse_float,
    parse_int,
    parse_roc_date,
    parse_roc_year_month,
)

TPEX_OPENAPI_BASE = "https://www.tpex.org.tw/openapi/v1"


def _normalize_row(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize irregular TPEx keys (leading spaces, multiple spaces) while keeping original lookup."""
    norm: dict[str, Any] = {}
    for k, v in raw.items():
        clean_key = " ".join(str(k).strip().split())
        norm[clean_key] = v
        norm[clean_key.replace(" ", "")] = v
    return norm


class TpexCollector:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def fetch_daily_quotes(self) -> dict[str, MarketQuote]:
        rows = self.http.get_json(
            f"{TPEX_OPENAPI_BASE}/tpex_mainboard_daily_close_quotes",
            timeout=12.0,
        )
        quotes: dict[str, MarketQuote] = {}
        if not isinstance(rows, list):
            return quotes
        for row in rows:
            code = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not code:
                continue
            close = parse_float(row.get("Close"))
            change = parse_float(row.get("Change"))
            change_pct: float | None = None
            if close is not None and change is not None:
                prev_close = close - change
                if prev_close > 0:
                    change_pct = (change / prev_close) * 100.0
            date_iso = parse_roc_date(row.get("Date")) or now_taipei().strftime("%Y-%m-%d")
            quotes[code] = MarketQuote(
                code=code,
                name=str(row.get("CompanyName", "")).strip(),
                market="TPEX",
                date=date_iso,
                open=parse_float(row.get("Open")),
                high=parse_float(row.get("High")),
                low=parse_float(row.get("Low")),
                close=close,
                change=change,
                change_pct=change_pct,
                volume_shares=parse_int(row.get("TradingShares")),
                trade_value_twd=parse_float(row.get("TransactionAmount")),
            )
        return quotes

    def fetch_valuations(self) -> dict[str, dict[str, float | None]]:
        rows = self.http.get_json(
            f"{TPEX_OPENAPI_BASE}/tpex_mainboard_peratio_analysis",
            timeout=15.0,
        )
        result: dict[str, dict[str, float | None]] = {}
        if not isinstance(rows, list):
            return result
        for row in rows:
            code = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not code:
                continue
            result[code] = {
                "pe_ratio": parse_float(row.get("PriceEarningRatio")),
                "dividend_yield": parse_float(row.get("YieldRatio")),
                "pb_ratio": parse_float(row.get("PriceBookRatio")),
            }
        return result

    def fetch_monthly_revenue(self) -> dict[str, dict[str, Any]]:
        rows = self.http.get_json(
            f"{TPEX_OPENAPI_BASE}/mopsfin_t187ap05_O",
            timeout=15.0,
        )
        result: dict[str, dict[str, Any]] = {}
        if not isinstance(rows, list):
            return result
        for row in rows:
            code = str(row.get("公司代號", "")).strip()
            if not code:
                continue
            result[code] = {
                "revenue_month": parse_roc_year_month(row.get("資料年月")),
                "revenue_mom_pct": parse_float(row.get("營業收入-上月比較增減(%)")),
                "revenue_yoy_pct": parse_float(row.get("營業收入-去年同月增減(%)")),
            }
        return result

    def fetch_institutional_by_stock(self) -> dict[str, dict[str, float | None]]:
        rows = self.http.get_json(
            f"{TPEX_OPENAPI_BASE}/tpex_3insti_daily_trading",
            timeout=15.0,
        )
        result: dict[str, dict[str, float | None]] = {}
        if not isinstance(rows, list):
            return result
        for raw in rows:
            row = _normalize_row(raw)
            code = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not code:
                continue
            foreign_shares = parse_float(
                row.get("ForeignInvestorsIncludeMainlandAreaInvestors-Difference")
            )
            trust_shares = parse_float(
                row.get("SecuritiesInvestmentTrustCompanies-Difference")
            )
            dealer_shares = parse_float(row.get("Dealers-Difference"))
            total_shares = parse_float(row.get("TotalDifference"))
            result[code] = {
                "foreign_net_lots": round(foreign_shares / 1000.0, 1) if foreign_shares is not None else None,
                "trust_net_lots": round(trust_shares / 1000.0, 1) if trust_shares is not None else None,
                "dealer_net_lots": round(dealer_shares / 1000.0, 1) if dealer_shares is not None else None,
                "total_inst_net_lots": round(total_shares / 1000.0, 1) if total_shares is not None else None,
            }
        return result

    def fetch_margin_balances(self) -> dict[str, dict[str, int | None]]:
        rows = self.http.get_json(
            f"{TPEX_OPENAPI_BASE}/tpex_mainboard_margin_balance",
            timeout=15.0,
        )
        result: dict[str, dict[str, int | None]] = {}
        if not isinstance(rows, list):
            return result
        for row in rows:
            code = str(row.get("SecuritiesCompanyCode", "")).strip()
            if not code:
                continue
            prev_margin = parse_int(row.get("MarginPurchaseBalancePreviousDay"))
            curr_margin = parse_int(row.get("MarginPurchaseBalance"))
            curr_short = parse_int(row.get("ShortSaleBalance"))
            net_change = (
                curr_margin - prev_margin
                if curr_margin is not None and prev_margin is not None
                else None
            )
            result[code] = {
                "margin_balance_lots": curr_margin,
                "margin_net_change_lots": net_change,
                "short_balance_lots": curr_short,
            }
        return result

    def fetch_tpex_index(self) -> tuple[float | None, float | None]:
        rows = self.http.get_json(f"{TPEX_OPENAPI_BASE}/tpex_index", timeout=10.0)
        if not isinstance(rows, list) or not rows:
            return None, None
        sorted_rows = sorted(rows, key=lambda r: str(r.get("Date", "")))
        latest = sorted_rows[-1]
        close = parse_float(latest.get("Close"))
        change = parse_float(latest.get("Change"))
        change_pct: float | None = None
        if close is not None and change is not None:
            prev = close - change
            if prev > 0:
                change_pct = round((change / prev) * 100.0, 2)
        return (round(close, 2) if close is not None else None), change_pct
