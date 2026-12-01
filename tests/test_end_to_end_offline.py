"""End-to-end offline integration test running the CLI pipeline in demo dry-run mode."""

import shutil
from pathlib import Path

from tw_stock_agent.cli import run_agent


def test_end_to_end_offline_demo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "rule_based")
    # Copy config files into temporary project root
    src_root = Path(__file__).resolve().parent.parent
    (tmp_path / "config").mkdir()
    shutil.copy(src_root / "config" / "settings.yaml", tmp_path / "config" / "settings.yaml")
    shutil.copy(src_root / "config" / "portfolio.yaml", tmp_path / "config" / "portfolio.yaml")

    result = run_agent(root_dir=tmp_path, mode="post_market", dry_run=True, offline_demo=True)
    assert result["market_date"] == "2026-11-30"
    assert Path(result["telegram_path"]).exists()
    assert Path(result["whatsapp_path"]).exists()
    assert Path(result["markdown_path"]).exists()
    assert Path(result["html_path"]).exists()

    import json as _json

    chart_paths = _json.loads(result["chart_paths"])
    assert len(chart_paths) == 2
    for cp in chart_paths:
        assert Path(cp).exists() and Path(cp).stat().st_size > 10_000

    html_text = Path(result["html_path"]).read_text(encoding="utf-8")
    assert "data:image/png;base64," in html_text

    tg_text = Path(result["telegram_path"]).read_text(encoding="utf-8")
    assert "<b>台股 AI 盤後完整總結</b>" in tg_text
    assert "台積電" in tg_text
    assert "聯發科" in tg_text
