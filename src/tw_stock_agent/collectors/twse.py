"""Taiwan Stock Exchange (TWSE) OpenAPI and RWD endpoint collector."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from tw_stock_agent.models import MarketQuote, NewsItem
from tw_stock_agent.utils.http import HttpClient
from tw_stock_agent.utils.parsing import (
    now_taipei,
    parse_float,
    parse_int,
    parse_roc_date,
    parse_roc_year_month,
)

TWSE_OPENAPI_BASE = "https://openapi.twse.com.tw/v1"
TWSE_RWD_BASE = "https://www.twse.com.tw/rwd/zh"


class TwseCollector:
    def __init__(self, http: HttpClient) -> None:
        self.http = http

    def fetch_daily_quotes(self) -> dict[str, MarketQuote]:
        rows = self.http.get_json(f"{TWSE_OPENAPI_BASE}/exchangeReport/STOCK_DAY_ALL")
        quotes: dict[str, MarketQuote] = {}
        if not isinstance(rows, list):
            return quotes

        for row in rows:
            code = str(row.get("Code", "")).strip()
            if not code:
                continue
            close = parse_float(row.get("ClosingPrice"))
            change = parse_float(row.get("Change"))
            change_pct: float | None = None
            if close is not None and change is not None:
                prev_close = close - change
                if prev_close > 0:
                    change_pct = (change / prev_close) * 100.0
            date_iso = parse_roc_date(row.get("Date")) or now_taipei().strftime("%Y-%m-%d")
            quotes[code] = MarketQuote(
                code=code,
                name=str(row.get("Name", "")).strip(),
                market="TWSE",
                date=date_iso,
                open=parse_float(row.get("OpeningPrice")),
                high=parse_float(row.get("HighestPrice")),
                low=parse_float(row.get("LowestPrice")),
                close=close,
                change=change,
                change_pct=change_pct,
                volume_shares=parse_int(row.get("TradeVolume")),
                trade_value_twd=parse_float(row.get("TradeValue")),
            )
        return quotes

    def fetch_valuations(self) -> dict[str, dict[str, float | None]]:
        rows = self.http.get_json(f"{TWSE_OPENAPI_BASE}/exchangeReport/BWIBBU_ALL")
        result: dict[str, dict[str, float | None]] = {}
        if not isinstance(rows, list):
            return result
        for row in rows:
            code = str(row.get("Code", "")).strip()
            if not code:
                continue
            result[code] = {
                "pe_ratio": parse_float(row.get("PEratio")),
                "dividend_yield": parse_float(row.get("DividendYield")),
                "pb_ratio": parse_float(row.get("PBratio")),
            }
        return result

    def fetch_margin_balances(self) -> dict[str, dict[str, int | None]]:
        rows = self.http.get_json(f"{TWSE_OPENAPI_BASE}/exchangeReport/MI_MARGN")
        result: dict[str, dict[str, int | None]] = {}
        if not isinstance(rows, list):
            return result
        for row in rows:
            code = str(row.get("股票代號", "")).strip()
            if not code:
                continue
            prev_margin = parse_int(row.get("融資前日餘額"))
            curr_margin = parse_int(row.get("融資今日餘額"))
            curr_short = parse_int(row.get("融券今日餘額"))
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

    def fetch_monthly_revenue(self) -> dict[str, dict[str, Any]]:
        rows = self.http.get_json(f"{TWSE_OPENAPI_BASE}/opendata/t187ap05_L")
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

    def fetch_material_disclosures(self) -> dict[str, list[NewsItem]]:
        rows = self.http.get_json(f"{TWSE_OPENAPI_BASE}/opendata/t187ap04_L")
        by_code: dict[str, list[NewsItem]] = {}
        if not isinstance(rows, list):
            return by_code
        for raw in rows:
            row = {str(k).strip(): v for k, v in raw.items()}
            code = str(row.get("公司代號", "")).strip()
            subject = str(row.get("主旨", "")).strip()
            if not code or not subject:
                continue
            pub_date = parse_roc_date(row.get("發言日期")) or ""
            by_code.setdefault(code, []).append(
                NewsItem(
                    title=subject,
                    source="TWSE 重大訊息",
                    published=pub_date,
                    category="mops",
                )
            )
        return by_code

    def fetch_institutional_by_stock(
        self, target_date: str | None = None, lookback_days: int = 7
    ) -> tuple[str | None, dict[str, dict[str, float | None]]]:
        """Fetch TWSE T86 institutional buy/sell (converted from shares to lots / 張)."""
        start_dt = (
            datetime.strptime(target_date, "%Y-%m-%d")
            if target_date
            else now_taipei().replace(tzinfo=None)
        )
        for offset in range(lookback_days):
            day = (start_dt - timedelta(days=offset)).strftime("%Y%m%d")
            try:
                payload = self.http.get_json(
                    f"{TWSE_RWD_BASE}/fund/T86",
                    params={"date": day, "selectType": "ALL", "response": "json"},
                )
            except Exception:
                continue
            if not isinstance(payload, dict) or payload.get("stat") != "OK":
                continue
            fields: list[str] = payload.get("fields") or []
            rows: list[list[Any]] = payload.get("data") or []
            if not fields or not rows:
                continue
            idx = {str(name).strip(): i for i, name in enumerate(fields)}
            code_i = idx.get("證券代號", 0)
            f_main_i = idx.get("外陸資買賣超股數(不含外資自營商)")
            f_prop_i = idx.get("外資自營商買賣超股數")
            trust_i = idx.get("投信買賣超股數")
            dealer_i = idx.get("自營商買賣超股數")
            total_i = idx.get("三大法人買賣超股數")

            parsed: dict[str, dict[str, float | None]] = {}
            for row in rows:
                if len(row) <= code_i:
                    continue
                code = str(row[code_i]).strip()
                if not code:
                    continue
                f_main = parse_float(row[f_main_i]) if f_main_i is not None and f_main_i < len(row) else None
                f_prop = parse_float(row[f_prop_i]) if f_prop_i is not None and f_prop_i < len(row) else None
                foreign_shares = (
                    (f_main or 0.0) + (f_prop or 0.0)
                    if (f_main is not None or f_prop is not None)
                    else None
                )
                trust_shares = parse_float(row[trust_i]) if trust_i is not None and trust_i < len(row) else None
                dealer_shares = parse_float(row[dealer_i]) if dealer_i is not None and dealer_i < len(row) else None
                total_shares = parse_float(row[total_i]) if total_i is not None and total_i < len(row) else None

                parsed[code] = {
                    "foreign_net_lots": round(foreign_shares / 1000.0, 1) if foreign_shares is not None else None,
                    "trust_net_lots": round(trust_shares / 1000.0, 1) if trust_shares is not None else None,
                    "dealer_net_lots": round(dealer_shares / 1000.0, 1) if dealer_shares is not None else None,
                    "total_inst_net_lots": round(total_shares / 1000.0, 1) if total_shares is not None else None,
                }
            return parse_roc_date(payload.get("date")) or f"{day[:4]}-{day[4:6]}-{day[6:8]}", parsed
        return None, {}

    def fetch_market_institutional_summary(
        self, target_date: str | None = None, lookback_days: int = 7
    ) -> dict[str, float | None]:
        """Fetch TWSE BFI82U aggregate institutional net flow in 億元."""
        start_dt = (
            datetime.strptime(target_date, "%Y-%m-%d")
            if target_date
            else now_taipei().replace(tzinfo=None)
        )
        for offset in range(lookback_days):
            day = (start_dt - timedelta(days=offset)).strftime("%Y%m%d")
            try:
                payload = self.http.get_json(
                    f"{TWSE_RWD_BASE}/fund/BFI82U",
                    params={"dayDate": day, "response": "json"},
                )
            except Exception:
                continue
            if not isinstance(payload, dict) or payload.get("stat") != "OK":
                continue
            rows = payload.get("data") or []
            if not rows:
                continue
            foreign_bil: float | None = None
            trust_bil: float | None = None
            dealer_prop_bil: float = 0.0
            dealer_hedge_bil: float = 0.0
            dealer_seen = False
            total_bil: float | None = None
            for row in rows:
                if len(row) < 4:
                    continue
                unit = str(row[0]).strip()
                net_twd = parse_float(row[3])
                if net_twd is None:
                    continue
                net_bil = round(net_twd / 1e8, 2)
                if "外資及陸資(不含外資自營商)" in unit:
                    foreign_bil = net_bil
                elif "投信" in unit:
                    trust_bil = net_bil
                elif "自營商(自行買賣)" in unit:
                    dealer_prop_bil = net_bil
                    dealer_seen = True
                elif "自營商(避險)" in unit:
                    dealer_hedge_bil = net_bil
                    dealer_seen = True
                elif unit == "合計":
                    total_bil = net_bil
            return {
                "foreign_market_net_bil": foreign_bil,
                "trust_market_net_bil": trust_bil,
                "dealer_market_net_bil": round(dealer_prop_bil + dealer_hedge_bil, 2) if dealer_seen else None,
                "total_inst_market_net_bil": total_bil,
            }
        return {}

    def fetch_stock_monthly_ohlcv(self, code: str, months: int = 4) -> list[dict[str, Any]]:
        """Fallback historical daily OHLCV via TWSE STOCK_DAY endpoint."""
        now_dt = now_taipei().replace(tzinfo=None)
        bars: list[dict[str, Any]] = []
        seen_dates: set[str] = set()
        # Walk month by month backward
        y, m = now_dt.year, now_dt.month
        month_list: list[str] = []
        for _ in range(months):
            month_list.append(f"{y:04d}{m:02d}01")
            m -= 1
            if m == 0:
                m = 12
                y -= 1
        for yyyymmdd in reversed(month_list):
            try:
                payload = self.http.get_json(
                    f"{TWSE_RWD_BASE}/exchangeReport/STOCK_DAY",
                    params={"date": yyyymmdd, "stockNo": code, "response": "json"},
                )
            except Exception:
                continue
            if not isinstance(payload, dict) or payload.get("stat") != "OK":
                continue
            for row in payload.get("data") or []:
                if len(row) < 7:
                    continue
                d_iso = parse_roc_date(row[0])
                o = parse_float(row[3])
                h = parse_float(row[4])
                l = parse_float(row[5])
                c = parse_float(row[6])
                v = parse_int(row[1])
                if not d_iso or c is None or d_iso in seen_dates:
                    continue
                seen_dates.add(d_iso)
                bars.append(
                    {
                        "date": d_iso,
                        "open": o if o is not None else c,
                        "high": h if h is not None else c,
                        "low": l if l is not None else c,
                        "close": c,
                        "volume": v or 0,
                    }
                )
        bars.sort(key=lambda x: x["date"])
        return bars
