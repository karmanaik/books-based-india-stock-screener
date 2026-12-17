from __future__ import annotations

import argparse
import json
import logging
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import requests

from .config import load_config
from .data import download_benchmark, download_history
from .indicators import analyze_symbol
from .priority import rank_candidates
from .report import write_outputs
from .universe import yahoo_nse_universe

IST = ZoneInfo("Asia/Kolkata")
LOG = logging.getLogger("india_technical_screener")


def main() -> int:
    parser = argparse.ArgumentParser(description="Daily Yahoo Finance India technical screener")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = load_config(args.config)

    run_now = datetime.now(IST)
    run_date = run_now.date().isoformat()
    LOG.info("Starting daily screen at %s IST", run_now.isoformat())

    universe, audit = yahoo_nse_universe(config)
    md_cfg = config["market_data"]
    benchmark_symbol = md_cfg.get("benchmark", "^NSEI")
    benchmark = download_benchmark(benchmark_symbol, md_cfg.get("history_period", "2y"))
    benchmark_date = pd.Timestamp(benchmark.index[-1]).date()
    # Screen the latest completed session available from Yahoo; the staleness guard below
    # prevents publishing data that is too old, including on manual/push runs.
    max_stale_days = int(md_cfg.get("max_stale_calendar_days", 5))
    stale_days = (run_now.date() - benchmark_date).days
    if stale_days > max_stale_days:
        raise RuntimeError(
            f"Benchmark {benchmark_symbol} is stale: last bar {benchmark_date} ({stale_days} days old)"
        )

    tickers = [item["symbol"] for item in universe]
    history, failures = download_history(
        tickers,
        period=md_cfg.get("history_period", "2y"),
        interval=md_cfg.get("interval", "1d"),
        batch_size=int(md_cfg.get("batch_size", 35)),
    )
    failure_pct = (len(failures) / len(tickers) * 100) if tickers else 100.0
    max_failure_pct = float(md_cfg.get("max_download_failure_pct", 20))
    if failure_pct > max_failure_pct:
        raise RuntimeError(
            f"History failures {len(failures)}/{len(tickers)} ({failure_pct:.1f}%) "
            f"exceed tolerance {max_failure_pct:.1f}%. No ranked output published."
        )

    by_symbol = {item["symbol"]: item for item in universe}
    rows: list[dict] = []
    insufficient = 0
    history_downloaded = len(history)
    for symbol, frame in history.items():
        item = by_symbol[symbol]
        if frame.empty:
            failures[symbol] = "Empty history"
            continue
        symbol_date = pd.Timestamp(frame.index[-1]).date()
        symbol_stale_days = (run_now.date() - symbol_date).days
        if symbol_stale_days > max_stale_days:
            failures[symbol] = (
                f"Stale history: last bar {symbol_date} "
                f"({symbol_stale_days} calendar days old)"
            )
            continue
        try:
            result = analyze_symbol(
                symbol=symbol,
                frame=frame,
                benchmark=benchmark,
                market_cap_inr=int(item["market_cap_inr"]),
                name=item.get("name", ""),
                config=config,
            )
            result["benchmark"] = benchmark_symbol
            result["currency"] = "INR"
            result["sector"] = item.get("sector") or "Unclassified"
            result["industry"] = item.get("industry") or "Unclassified"
            rows.append(result)
        except ValueError as exc:
            insufficient += 1
            failures[symbol] = str(exc)
            LOG.warning("Skipping %s: %s", symbol, exc)

    if not rows:
        raise RuntimeError("No symbols produced valid indicator rows.")

    rows = rank_candidates(rows, config)

    latest_dates = [pd.Timestamp(frame.index[-1]).date() for frame in history.values() if not frame.empty]
    market_data_date = max(latest_dates).isoformat() if latest_dates else None
    market_date_stale_days = (
        (run_now.date() - max(latest_dates)).days if latest_dates else None
    )
    if market_date_stale_days is not None and market_date_stale_days > max_stale_days:
        raise RuntimeError(
            f"Stock history is stale: latest returned date {market_data_date} "
            f"({market_date_stale_days} days old)."
        )

    for row in audit:
        symbol = row["symbol"]
        if row.get("exclusion_reason"):
            continue
        if symbol in failures:
            row["exclusion_reason"] = failures[symbol]
        elif symbol not in history:
            row["exclusion_reason"] = "History not returned"

    metadata = {
        "run_datetime_ist": run_now.isoformat(),
        "run_date_ist": run_date,
        "run_datetime_utc": datetime.now(timezone.utc).isoformat(),
        "data_provider": "Yahoo Finance via yfinance",
        "universe_exchange": config["universe"].get("exchange", "NSI"),
        "universe_scope": "Yahoo Finance NSE screener results; not exchange-certified complete coverage",
        "market_cap_floor_inr": int(config["universe"]["min_market_cap_inr"]),
        "market_cap_floor_crore": int(config["universe"]["min_market_cap_inr"]) / 10_000_000,
        "universe_quotes": len(audit),
        "universe_eligible": len(universe),
        "history_downloaded": history_downloaded,
        "history_failed": len(failures),
        "history_failure_pct": round(failure_pct, 2),
        "insufficient_history": insufficient,
        "ranked_rows": len(rows),
        "market_data_date": market_data_date,
        "benchmark": benchmark_symbol,
        "benchmark_date": benchmark_date.isoformat(),
        "benchmark_stale_calendar_days": stale_days,
        "highlight_threshold": int(config["screen"].get("min_score_to_highlight", 5)),
        "priority_eligible": sum(1 for row in rows if row.get("priority_eligible")),
        "priority_count": sum(1 for row in rows if row.get("priority_status") == "Priority"),
        "priority_threshold": float(config.get("priority", {}).get("min_priority_score", 82)),
        "failures": failures,
        "config": config,
    }

    previous_snapshot = None
    pages_url = config.get("output", {}).get("site_url")
    if pages_url:
        try:
            response = requests.get(
                f"{pages_url.rstrip('/')}/latest.json",
                headers={"Cache-Control": "no-cache"},
                timeout=12,
            )
            if response.ok:
                previous_snapshot = response.json()
                LOG.info("Loaded previous published snapshot for change detection")
        except Exception as exc:
            LOG.warning("Previous published snapshot unavailable: %s", exc)

    output_dir = write_outputs(
        rows, audit, metadata, config,
        chart_histories=history,
        previous_snapshot=previous_snapshot,
    )
    (output_dir / "latest_run_metadata.json").write_text(
        json.dumps(metadata, indent=2, default=str), encoding="utf-8"
    )
    LOG.info(
        "Completed: %s ranked; %s priority candidates; outputs=%s",
        len(rows),
        sum(r["priority_status"] == "Priority" for r in rows),
        output_dir,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
