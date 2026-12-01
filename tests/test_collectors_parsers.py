"""Unit tests for TWSE and TPEx collectors using realistic sanitized JSON payloads."""

from unittest.mock import MagicMock

from tw_stock_agent.collectors.tpex import TpexCollector
from tw_stock_agent.collectors.twse import TwseCollector
from tw_stock_agent.utils.http import HttpClient


def test_twse_t86_and_bfi82u_avoid_double_counting() -> None:
    http = HttpClient()
    http.get_json = MagicMock(
        side_effect=[
            {
                "stat": "OK",
                "date": "20261130",
                "fields": [
                    "證券代號",
                    "證券名稱",
                    "外陸資買進股數(不含外資自營商)",
                    "外陸資賣出股數(不含外資自營商)",
                    "外陸資買賣超股數(不含外資自營商)",
                    "外資自營商買進股數",
                    "外資自營商賣出股數",
                    "外資自營商買賣超股數",
                    "投信買進股數",
                    "投信賣出股數",
                    "投信買賣超股數",
                    "自營商買賣超股數",
                    "自營商買進股數(自行買賣)",
                    "自營商賣出股數(自行買賣)",
                    "自營商買賣超股數(自行買賣)",
                    "自營商買進股數(避險)",
                    "自營商賣出股數(避險)",
                    "自營商買賣超股數(避險)",
                    "三大法人買賣超股數",
                ],
                "data": [
                    [
                        "2330", "台積電",
                        "10,000,000", "4,000,000", "6,000,000",
                        "500,000", "200,000", "300,000",
                        "1,200,000", "200,000", "1,000,000",
                        "200,000",
                        "300,000", "150,000", "150,000",
                        "100,000", "50,000", "50,000",
                        "7,500,000",
                    ]
                ],
            },
            {
                "stat": "OK",
                "date": "20261130",
                "fields": ["單位名稱", "買進金額", "賣出金額", "買賣差額"],
                "data": [
                    ["自營商(自行買賣)", "1,000,000,000", "500,000,000", "500,000,000"],
                    ["自營商(避險)", "2,000,000,000", "1,500,000,000", "500,000,000"],
                    ["投信", "5,000,000,000", "2,000,000,000", "3,000,000,000"],
                    ["外資及陸資(不含外資自營商)", "50,000,000,000", "40,000,000,000", "10,000,000,000"],
                    ["外資自營商", "100,000,000", "100,000,000", "0"],
                    ["合計", "58,000,000,000", "44,000,000,000", "14,000,000,000"],
                ],
            },
        ]
    )

    twse = TwseCollector(http)
    d, inst = twse.fetch_institutional_by_stock(target_date="2026-11-30", lookback_days=1)
    assert d == "2026-11-30"
    assert inst["2330"]["foreign_net_lots"] == 6300.0
    assert inst["2330"]["trust_net_lots"] == 1000.0
    assert inst["2330"]["dealer_net_lots"] == 200.0
    assert inst["2330"]["total_inst_net_lots"] == 7500.0

    summary = twse.fetch_market_institutional_summary(target_date="2026-11-30", lookback_days=1)
    assert summary["foreign_market_net_bil"] == 100.0
    assert summary["trust_market_net_bil"] == 30.0
    assert summary["dealer_market_net_bil"] == 10.0
    assert summary["total_inst_market_net_bil"] == 140.0


def test_tpex_quirky_keys_and_missing_values() -> None:
    http = HttpClient()
    http.get_json = MagicMock(
        side_effect=[
            [
                {
                    "Date": "1151130",
                    "SecuritiesCompanyCode": "6488",
                    "CompanyName": "環球晶",
                    "PriceEarningRatio": "---",
                    "YieldRatio": " 2.54 ",
                    "PriceBookRatio": "3.10",
                }
            ],
            [
                {
                    "Date": "1151130",
                    "SecuritiesCompanyCode": "6488",
                    "CompanyName": "環球晶",
                    "ForeignInvestorsInclude MainlandAreaInvestors-Difference": "500000",
                    "SecuritiesInvestmentTrustCompanies-Difference": "-100000",
                    "Dealers-Difference": "50000",
                    "TotalDifference": "450000",
                }
            ],
        ]
    )

    tpex = TpexCollector(http)
    val = tpex.fetch_valuations()
    assert val["6488"]["pe_ratio"] is None
    assert val["6488"]["dividend_yield"] == 2.54

    inst = tpex.fetch_institutional_by_stock()
    assert inst["6488"]["foreign_net_lots"] == 500.0
    assert inst["6488"]["trust_net_lots"] == -100.0
    assert inst["6488"]["total_inst_net_lots"] == 450.0
