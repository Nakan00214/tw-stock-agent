"""Command-line entry point for Taiwan Stock AI Research & Daily Brief Agent."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from tw_stock_agent.analysis.pipeline import build_demo_bundle, run_data_pipeline
from tw_stock_agent.config import load_config
from tw_stock_agent.llm.synthesizer import synthesize_brief
from tw_stock_agent.notifiers.dispatcher import dispatch_notifications
from tw_stock_agent.reporting.charts import render_brief_charts
from tw_stock_agent.reporting.formatter import (
    format_html_dashboard,
    format_markdown_report,
    format_telegram_digest,
    format_whatsapp_digest,
)


def run_agent(
    root_dir: Path,
    mode: str = "post_market",
    dry_run: bool = False,
    offline_demo: bool = False,
) -> dict[str, str]:
    cfg = load_config(root_dir=root_dir)
    finmind_token = (os.environ.get("FINMIND_TOKEN") or "").strip()

    bundle = (
        build_demo_bundle()
        if offline_demo
        else run_data_pipeline(cfg, mode=mode, finmind_token=finmind_token)
    )

    allow_fallback = bool(cfg.settings.get("report", {}).get("allow_rule_based_fallback", True))
    brief = synthesize_brief(bundle, allow_fallback=allow_fallback)

    out_dir = cfg.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    chart_paths: list[Path] = []
    try:
        chart_paths = render_brief_charts(brief, out_dir)
    except Exception:
        chart_paths = []

    public_url = (os.environ.get("PUBLIC_REPORT_URL") or "").strip()
    telegram_text = format_telegram_digest(
        brief,
        public_report_url=public_url,
        compact_with_charts=bool(chart_paths),
    )
    whatsapp_text = format_whatsapp_digest(brief, public_report_url=public_url)
    markdown_text = format_markdown_report(brief)
    html_text = format_html_dashboard(brief, chart_paths=chart_paths)

    tg_path = out_dir / "latest_telegram.txt"
    wa_path = out_dir / "latest_whatsapp.txt"
    md_path = out_dir / "latest.md"
    html_path = out_dir / "latest.html"

    tg_path.write_text(telegram_text, encoding="utf-8")
    wa_path.write_text(whatsapp_text, encoding="utf-8")
    md_path.write_text(markdown_text, encoding="utf-8")
    html_path.write_text(html_text, encoding="utf-8")

    # Archive dated copies as well
    (out_dir / f"brief_{brief.market_date}.md").write_text(markdown_text, encoding="utf-8")

    # Write GitHub Actions Job Summary if running inside CI
    summary_env = os.environ.get("GITHUB_STEP_SUMMARY", "").strip()
    if summary_env:
        try:
            with open(summary_env, "a", encoding="utf-8") as fh:
                fh.write(markdown_text + "\n")
        except Exception:
            pass

    notif_status = dispatch_notifications(
        cfg=cfg,
        brief=brief,
        whatsapp_text=whatsapp_text,
        markdown_text=markdown_text,
        html_text=html_text,
        dry_run=dry_run,
        telegram_text=telegram_text,
        chart_paths=chart_paths,
    )

    return {
        "market_date": brief.market_date,
        "llm_provider": brief.llm_provider_used,
        "chart_paths": json.dumps([str(p) for p in chart_paths], ensure_ascii=False),
        "telegram_path": str(tg_path),
        "whatsapp_path": str(wa_path),
        "markdown_path": str(md_path),
        "html_path": str(html_path),
        "notifications": json.dumps(notif_status, ensure_ascii=False),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Taiwan Stock AI Daily Brief Agent")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Fetch market data, analyze, synthesize brief, and push notifications")
    run_p.add_argument("--root", type=Path, default=Path.cwd(), help="Project root directory")
    run_p.add_argument("--mode", choices=["post_market", "pre_market"], default="post_market")
    run_p.add_argument("--dry-run", action="store_true", help="Generate reports without sending push messages")
    run_p.add_argument("--offline-demo", action="store_true", help="Use offline demo dataset")

    args = parser.parse_args()
    if args.command == "run":
        result = run_agent(
            root_dir=args.root,
            mode=args.mode,
            dry_run=args.dry_run,
            offline_demo=args.offline_demo,
        )
        print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
