"""Configuration loader merging YAML files and environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from tw_stock_agent.models import HoldingPosition


def load_dotenv_file(dotenv_path: Path) -> None:
    """Load simple KEY=VALUE lines from .env without overriding already-set env vars."""
    if not dotenv_path.exists():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


@dataclass
class AppConfig:
    root_dir: Path
    settings: dict[str, Any]
    risk_tolerance: str
    trading_style: str
    max_single_position_pct: float
    holdings: list[HoldingPosition] = field(default_factory=list)
    watchlist: list[str] = field(default_factory=list)
    scan_universe: list[str] = field(default_factory=list)

    @property
    def output_dir(self) -> Path:
        rel = self.settings.get("report", {}).get("output_dir", "reports")
        p = Path(rel)
        return p if p.is_absolute() else self.root_dir / p

    @property
    def request_timeout_sec(self) -> float:
        return float(self.settings.get("data_sources", {}).get("request_timeout_sec", 15))


def load_config(
    root_dir: Path | None = None,
    settings_path: Path | None = None,
    portfolio_path: Path | None = None,
) -> AppConfig:
    base = (root_dir or Path.cwd()).resolve()
    load_dotenv_file(base / ".env")

    s_path = settings_path or (base / "config" / "settings.yaml")
    p_path = portfolio_path or (base / "config" / "portfolio.yaml")

    settings = yaml.safe_load(s_path.read_text(encoding="utf-8")) if s_path.exists() else {}
    portfolio = yaml.safe_load(p_path.read_text(encoding="utf-8")) if p_path.exists() else {}

    profile = portfolio.get("profile", {})
    holdings: list[HoldingPosition] = []
    for item in portfolio.get("holdings", []) or []:
        code = str(item.get("code", "")).strip().upper()
        if not code:
            continue
        raw_cost = item.get("avg_cost")
        avg_cost = float(raw_cost) if raw_cost not in (None, "", 0, 0.0) else None
        holdings.append(
            HoldingPosition(
                code=code,
                name=str(item.get("name", code)).strip(),
                shares=float(item.get("shares", 0)),
                avg_cost=avg_cost,
                thesis=str(item.get("thesis", "")).strip(),
                target_price=float(item["target_price"]) if item.get("target_price") else None,
                custom_stop_loss=float(item["custom_stop_loss"]) if item.get("custom_stop_loss") else None,
                market=str(item.get("market", "AUTO")).strip().upper() or "AUTO",
                dividends_received=float(item.get("dividends_received") or 0.0),
            )
        )

    watchlist = [str(x).strip().upper() for x in (portfolio.get("watchlist") or []) if str(x).strip()]
    scan_universe = [str(x).strip().upper() for x in (portfolio.get("scan_universe") or []) if str(x).strip()]

    return AppConfig(
        root_dir=base,
        settings=settings or {},
        risk_tolerance=str(profile.get("risk_tolerance", "balanced")),
        trading_style=str(profile.get("trading_style", "swing")),
        max_single_position_pct=float(profile.get("max_single_position_pct", 25)),
        holdings=holdings,
        watchlist=watchlist,
        scan_universe=scan_universe,
    )
