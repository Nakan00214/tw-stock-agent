"""Global macro snapshot, index trends, and 90-day stock OHLCV history collector."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from tw_stock_agent.collectors.twse import TwseCollector
from tw_stock_agent.models import MacroSnapshot, MarketQuote
from tw_stock_agent.utils.http import HttpClient
from tw_stock_agent.utils.parsing import now_taipei


YAHOO_CHART_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"


class MacroAndHistoryCollector:
    def __init__(self, http: HttpClient, finmind_token: str = "") -> None:
        self.http = http
        self.finmind_token = finmind_token.strip()
        self.twse_fallback = TwseCollector(http)

    def fetch_yahoo_ohlcv(self, symbol: str, range_str: str = "6mo") -> list[dict[str, Any]]:
        _, bars = self._fetch_yahoo_chart_raw(symbol, range_str=range_str)
        return bars

    def _fetch_yahoo_chart_raw(
        self, symbol: str, range_str: str = "6mo"
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        try:
            payload = self.http.get_json(
                YAHOO_CHART_URL.format(symbol=symbol),
                params={"range": range_str, "interval": "1d"},
            )
            result = ((payload or {}).get("chart") or {}).get("result") or []
            if not result:
                return {}, []
            node = result[0]
            meta = node.get("meta") or {}
            timestamps = node.get("timestamp") or []
            quote = ((node.get("indicators") or {}).get("quote") or [{}])[0]
            opens = quote.get("open") or []
            highs = quote.get("high") or []
            lows = quote.get("low") or []
            closes = quote.get("close") or []
            volumes = quote.get("volume") or []

            bars: list[dict[str, Any]] = []
            seen: set[str] = set()
            for i, ts in enumerate(timestamps):
                c = closes[i] if i < len(closes) else None
                if c is None:
                    continue
                date_iso = datetime.utcfromtimestamp(int(ts)).strftime("%Y-%m-%d")
                if date_iso in seen:
                    continue
                seen.add(date_iso)
                o = opens[i] if i < len(opens) and opens[i] is not None else c
                h = highs[i] if i < len(highs) and highs[i] is not None else c
                l = lows[i] if i < len(lows) and lows[i] is not None else c
                v = volumes[i] if i < len(volumes) and volumes[i] is not None else 0
                bars.append(
                    {
                        "date": date_iso,
                        "open": float(o),
                        "high": float(h),
                        "low": float(l),
                        "close": float(c),
                        "volume": int(v),
                    }
                )
            bars.sort(key=lambda x: x["date"])
            return meta, bars
        except Exception:
            return {}, []

    def fetch_us_quote_and_history(
        self, symbol: str, fallback_name: str = ""
    ) -> tuple[MarketQuote | None, list[dict[str, Any]]]:
        meta, bars = self._fetch_yahoo_chart_raw(symbol, range_str="6mo")
        if not bars:
            return None, []
        latest = bars[-1]
        prev_close = bars[-2]["close"] if len(bars) >= 2 else meta.get("chartPreviousClose")
        close = float(latest["close"])
        change = (close - float(prev_close)) if prev_close else None
        change_pct = ((change / float(prev_close)) * 100.0) if (change is not None and prev_close) else None
        quote = MarketQuote(
            code=symbol.upper(),
            name=str(meta.get("shortName") or fallback_name or symbol).strip(),
            market="US",
            date=str(latest["date"]),
            currency=str(meta.get("currency") or "USD").upper(),
            open=round(float(latest["open"]), 2),
            high=round(float(latest["high"]), 2),
            low=round(float(latest["low"]), 2),
            close=round(close, 2),
            change=round(change, 2) if change is not None else None,
            change_pct=round(change_pct, 2) if change_pct is not None else None,
            volume_shares=int(latest.get("volume") or 0),
        )
        return quote, bars

    def fetch_stock_history(self, code: str, market: str = "TWSE") -> list[dict[str, Any]]:
        if market == "US":
            return self.fetch_yahoo_ohlcv(code, range_str="6mo")
        suffixes = [".TW", ".TWO"] if market == "TWSE" else [".TWO", ".TW"]
        for suffix in suffixes:
            bars = self.fetch_yahoo_ohlcv(f"{code}{suffix}", range_str="6mo")
            if len(bars) >= 20:
                return bars
        if market == "TWSE":
            bars = self.twse_fallback.fetch_stock_monthly_ohlcv(code, months=4)
            if bars:
                return bars
        return self._fetch_finmind_price(code, days=120)

    def _fetch_finmind_price(self, code: str, days: int = 120) -> list[dict[str, Any]]:
        start = (now_taipei().replace(tzinfo=None) - timedelta(days=days)).strftime("%Y-%m-%d")
        params: dict[str, Any] = {
            "dataset": "TaiwanStockPrice",
            "data_id": code,
            "start_date": start,
        }
        if self.finmind_token:
            params["token"] = self.finmind_token
        try:
            payload = self.http.get_json(FINMIND_URL, params=params)
            rows = payload.get("data") or []
            bars: list[dict[str, Any]] = []
            for row in rows:
                c = row.get("close")
                if c is None:
                    continue
                bars.append(
                    {
                        "date": str(row.get("date", "")),
                        "open": float(row.get("open", c)),
                        "high": float(row.get("max", c)),
                        "low": float(row.get("min", c)),
                        "close": float(c),
                        "volume": int(row.get("Trading_Volume", 0)),
                    }
                )
            bars.sort(key=lambda x: x["date"])
            return bars
        except Exception:
            return []

    def fetch_institutional_streak(self, code: str, days: int = 14) -> dict[str, Any]:
        """Optional FinMind lookup for 5-day cumulative foreign/trust net lots & consecutive buy/sell days."""
        start = (now_taipei().replace(tzinfo=None) - timedelta(days=days)).strftime("%Y-%m-%d")
        params: dict[str, Any] = {
            "dataset": "TaiwanStockInstitutionalInvestorsBuySell",
            "data_id": code,
            "start_date": start,
        }
        if self.finmind_token:
            params["token"] = self.finmind_token
        try:
            payload = self.http.get_json(FINMIND_URL, params=params)
            rows = payload.get("data") or []
            if not rows:
                return {}
            by_date: dict[str, dict[str, float]] = {}
            for row in rows:
                d = str(row.get("date", ""))
                name = str(row.get("name", ""))
                net = (float(row.get("buy", 0)) - float(row.get("sell", 0))) / 1000.0
                day_bucket = by_date.setdefault(d, {"foreign": 0.0, "trust": 0.0, "dealer": 0.0})
                if "Foreign" in name:
                    day_bucket["foreign"] += net
                elif "Investment_Trust" in name:
                    day_bucket["trust"] += net
                elif "Dealer" in name:
                    day_bucket["dealer"] += net

            dates = sorted(by_date.keys())
            recent5 = dates[-5:]
            f_5d = round(sum(by_date[d]["foreign"] for d in recent5), 1)
            t_5d = round(sum(by_date[d]["trust"] for d in recent5), 1)

            def calc_streak(key: str) -> int:
                streak = 0
                for d in reversed(dates):
                    val = by_date[d][key]
                    if streak == 0:
                        if val > 0:
                            streak = 1
                        elif val < 0:
                            streak = -1
                        else:
                            break
                    elif streak > 0 and val > 0:
                        streak += 1
                    elif streak < 0 and val < 0:
                        streak -= 1
                    else:
                        break
                return streak

            return {
                "foreign_5d_lots": f_5d,
                "trust_5d_lots": t_5d,
                "foreign_streak_days": calc_streak("foreign"),
                "trust_streak_days": calc_streak("trust"),
            }
        except Exception:
            return {}

    def _latest_and_pct(
        self, symbol: str, range_str: str = "1mo"
    ) -> tuple[float | None, float | None, str | None, list[dict[str, Any]]]:
        bars = self.fetch_yahoo_ohlcv(symbol, range_str=range_str)
        if len(bars) < 2:
            if len(bars) == 1:
                return round(bars[0]["close"], 2), None, bars[0]["date"], bars
            return None, None, None, []
        curr = bars[-1]["close"]
        prev = bars[-2]["close"]
        pct = ((curr - prev) / prev) * 100.0 if prev else None
        return round(curr, 2), (round(pct, 2) if pct is not None else None), bars[-1]["date"], bars

    def fetch_macro_snapshot(self, inst_summary: dict[str, float | None] | None = None) -> MacroSnapshot:
        taiex_c, taiex_pct, taiex_date, taiex_bars = self._latest_and_pct("^TWII", range_str="3mo")
        tpex_c, tpex_pct, _, _ = self._latest_and_pct("^TWOII")
        _, sox_pct, _, _ = self._latest_and_pct("^SOX")
        _, nq_pct, _, _ = self._latest_and_pct("^IXIC")
        _, sp_pct, _, _ = self._latest_and_pct("^GSPC")
        tsm_c, tsm_pct, _, _ = self._latest_and_pct("TSM")
        fx_c, _, _, _ = self._latest_and_pct("TWD=X")
        vix_c, _, _, _ = self._latest_and_pct("^VIX")

        inst = inst_summary or {}
        total_inst = inst.get("total_inst_market_net_bil")
        regime, exposure = self._classify_regime(
            taiex_pct=taiex_pct,
            sox_pct=sox_pct,
            vix_close=vix_c,
            total_inst_bil=total_inst,
        )
        return MacroSnapshot(
            as_of_date=taiex_date or now_taipei().strftime("%Y-%m-%d"),
            taiex_close=taiex_c,
            taiex_change_pct=taiex_pct,
            tpex_close=tpex_c,
            tpex_change_pct=tpex_pct,
            sox_change_pct=sox_pct,
            nasdaq_change_pct=nq_pct,
            sp500_change_pct=sp_pct,
            tsm_adr_price=tsm_c,
            tsm_adr_change_pct=tsm_pct,
            usd_twd=fx_c,
            vix_close=vix_c,
            foreign_market_net_bil=inst.get("foreign_market_net_bil"),
            trust_market_net_bil=inst.get("trust_market_net_bil"),
            dealer_market_net_bil=inst.get("dealer_market_net_bil"),
            total_inst_market_net_bil=total_inst,
            market_regime=regime,
            suggested_exposure=exposure,
            taiex_history=taiex_bars[-45:],
        )

    @staticmethod
    def _classify_regime(
        taiex_pct: float | None,
        sox_pct: float | None,
        vix_close: float | None,
        total_inst_bil: float | None,
    ) -> tuple[str, str]:
        score = 0
        if taiex_pct is not None:
            score += 1 if taiex_pct > 0.3 else (-1 if taiex_pct < -0.5 else 0)
        if sox_pct is not None:
            score += 1 if sox_pct > 0.5 else (-1 if sox_pct < -1.0 else 0)
        if total_inst_bil is not None:
            score += 1 if total_inst_bil > 50 else (-1 if total_inst_bil < -80 else 0)
        if vix_close is not None and vix_close >= 24:
            score -= 1

        if score >= 2:
            return "偏多攻擊（量價與籌碼順風）", "65%–80%（順勢分批操作，嚴守移動停利）"
        if score == 1:
            return "溫和偏多（輪動格局）", "55%–70%（選股不追高，聚焦強勢主流）"
        if score == 0:
            return "中性震盪（多空拉鋸）", "40%–55%（保留現金彈性，汰弱留強）"
        return "保守防禦（波動／賣壓升溫）", "20%–40%（優先減碼弱勢股、拉高現金比重）"
