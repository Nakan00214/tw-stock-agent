"""Tests for ROC date parsing, dirty numeric handling, and TW fee/tax P&L calculations."""

from tw_stock_agent.utils.parsing import (
    estimate_tw_sell_net_pnl_pct,
    is_common_stock_code,
    parse_float,
    parse_int,
    parse_roc_date,
    parse_roc_year_month,
)


def test_parse_float_never_turns_missing_into_zero() -> None:
    assert parse_float("") is None
    assert parse_float("---") is None
    assert parse_float("----") is None
    assert parse_float("N/A") is None
    assert parse_float("-") is None
    assert parse_float(" -2.54 ") == -2.54
    assert parse_float("1,234.50") == 1234.5
    assert parse_float("+0.17") == 0.17
    assert parse_float("0.00") == 0.0


def test_parse_int() -> None:
    assert parse_int("66,858,549") == 66858549
    assert parse_int("---") is None


def test_parse_roc_dates() -> None:
    assert parse_roc_date("1151130") == "2026-11-30"
    assert parse_roc_date("115/11/30") == "2026-11-30"
    assert parse_roc_date("20261130") == "2026-11-30"
    assert parse_roc_date("2026-11-30") == "2026-11-30"
    assert parse_roc_year_month("11510") == "2026-10"
    assert parse_roc_year_month("115/10") == "2026-10"


def test_is_common_stock_code() -> None:
    assert is_common_stock_code("2330") is True
    assert is_common_stock_code("0050") is True
    assert is_common_stock_code("00878") is True
    assert is_common_stock_code("031234") is False  # warrant
    assert is_common_stock_code("00400A") is False


def test_tw_net_pnl_includes_fees_and_tax() -> None:
    # Breakeven price should be slightly negative net after commission + 0.3% tax
    net_flat = estimate_tw_sell_net_pnl_pct(100.0, 100.0)
    assert net_flat is not None
    assert -0.6 < net_flat < -0.4

    net_up = estimate_tw_sell_net_pnl_pct(100.0, 110.0)
    assert net_up is not None
    assert 9.3 < net_up < 9.6
