from __future__ import annotations

import csv
import html
import json
import math
import shutil
from pathlib import Path
from urllib.parse import quote
from typing import Any


def write_outputs(
    rows: list[dict[str, Any]],
    audit_rows: list[dict[str, Any]],
    metadata: dict[str, Any],
    config: dict[str, Any],
    chart_histories: dict[str, Any] | None = None,
    previous_snapshot: dict[str, Any] | None = None,
) -> Path:
    out_dir = Path(config["output"].get("directory", "outputs"))
    out_dir.mkdir(parents=True, exist_ok=True)
    threshold = int(config["screen"].get("min_score_to_highlight", 5))
    highlighted = [row for row in rows if row["score"] >= threshold]

    def write_csv(path: Path, data: list[dict[str, Any]]) -> None:
        if not data:
            path.write_text("", encoding="utf-8")
            return
        keys = list(dict.fromkeys(k for item in data for k in item.keys()))
        with path.open("w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.DictWriter(handle, fieldnames=keys, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(data)

    write_csv(out_dir / "latest_ranked.csv", rows)
    write_csv(out_dir / "latest_candidates.csv", highlighted)
    write_csv(out_dir / "universe_audit.csv", audit_rows)

    chart_count = _write_chart_data(out_dir, chart_histories or {})
    changes = _build_changes(rows, previous_snapshot)
    sectors = _build_sector_summary(rows)

    payload = {
        "metadata": metadata,
        "screen_definition": {
            "min_market_cap_inr": config["universe"]["min_market_cap_inr"],
            "min_market_cap_crore": config["universe"]["min_market_cap_inr"] / 10_000_000,
            "minimum_score_to_highlight": threshold,
        },
        "ranked": rows,
        "highlighted": highlighted,
        "changes": changes,
        "sectors": sectors,
        "chart_data_count": chart_count,
    }
    (out_dir / "latest.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
    )
    _write_dashboard(out_dir / "latest_dashboard.html", payload, threshold)
    _write_simple_report(out_dir / "latest.html", rows, highlighted, metadata, threshold)

    if config["output"].get("keep_daily_archive", True):
        date_tag = metadata["run_date_ist"]
        archive = out_dir / "archive" / date_tag
        archive.mkdir(parents=True, exist_ok=True)
        for name in (
            "latest_ranked.csv", "latest_candidates.csv", "universe_audit.csv",
            "latest.json", "latest.html", "latest_dashboard.html",
        ):
            source = out_dir / name
            if source.exists():
                (archive / name.replace("latest", date_tag)).write_bytes(source.read_bytes())
    return out_dir



def _write_chart_data(out_dir: Path, histories: dict[str, Any]) -> int:
    """Write compact, per-symbol OHLCV files for lazy chart loading on GitHub Pages."""
    chart_dir = out_dir / "chart_data"
    if chart_dir.exists():
        shutil.rmtree(chart_dir)
    chart_dir.mkdir(parents=True, exist_ok=True)

    manifest: dict[str, str] = {}
    for symbol, frame in histories.items():
        if frame is None or frame.empty:
            continue
        bars = []
        tail = frame.tail(520)
        for timestamp, row in tail.iterrows():
            values = [row.get("Open"), row.get("High"), row.get("Low"), row.get("Close"), row.get("Volume")]
            try:
                o, h, low, close, volume = [float(v) for v in values]
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(v) for v in (o, h, low, close, volume)):
                continue
            bars.append([
                timestamp.date().isoformat(),
                round(o, 4), round(h, 4), round(low, 4), round(close, 4),
                int(max(0, volume)),
            ])
        if not bars:
            continue
        filename = quote(symbol, safe="") + ".json"
        (chart_dir / filename).write_text(
            json.dumps({"symbol": symbol, "bars": bars}, separators=(",", ":")),
            encoding="utf-8",
        )
        manifest[symbol] = "chart_data/" + filename

    (out_dir / "chart_manifest.json").write_text(
        json.dumps({"symbols": manifest, "bar_limit": 520}, separators=(",", ":")),
        encoding="utf-8",
    )
    return len(manifest)


def _build_changes(
    rows: list[dict[str, Any]],
    previous_snapshot: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    previous_rows = (previous_snapshot or {}).get("ranked") or []
    old_by_symbol = {row.get("symbol"): row for row in previous_rows}
    previous_has_priority = any("priority_status" in row for row in previous_rows)
    changes: list[dict[str, Any]] = []
    for rank, row in enumerate(rows, start=1):
        symbol = row.get("symbol")
        old = old_by_symbol.get(symbol)
        current_priority_rank = row.get("priority_rank")
        if old is None:
            if row.get("priority_status") == "Priority":
                changes.append({
                    "symbol": symbol, "name": row.get("name"), "rank": rank,
                    "type": "New priority candidate",
                    "detail": f"Newly tracked and entered priority band · {row.get('priority_score', 0)}/100",
                    "score_change": None, "rank_change": None,
                })
            continue

        score_change = int(row.get("score", 0)) - int(old.get("score", 0))
        setup_changed = row.get("setup") != old.get("setup")
        old_status = old.get("priority_status")
        new_status = row.get("priority_status")
        priority_changed = previous_has_priority and old_status != new_status
        prior_rank = old.get("priority_rank") if previous_has_priority else None
        rank_change = (
            int(prior_rank) - int(current_priority_rank)
            if prior_rank is not None and current_priority_rank is not None
            and old_status == "Priority" and new_status == "Priority"
            else None
        )

        if priority_changed:
            if new_status == "Priority":
                kind = "Entered priority band"
                detail = f"Priority score {row.get('priority_score')} · book score {row.get('score')}/10"
            elif old_status == "Priority":
                kind = "Left priority band"
                detail = f"Priority score {old.get('priority_score')} → {row.get('priority_score')} · now {new_status}"
            else:
                kind = "Priority band changed"
                detail = f"{old_status} → {new_status}"
        elif setup_changed:
            kind = "Setup changed"
            detail = f"{old.get('setup', 'Unknown')} → {row.get('setup', 'Unknown')}"
        elif score_change:
            kind = "Score improved" if score_change > 0 else "Score weakened"
            detail = f"Book score {old.get('score')} → {row.get('score')}"
        elif rank_change is not None and abs(rank_change) >= 5:
            kind = "Priority rank moved"
            detail = f"Priority rank {prior_rank} → {current_priority_rank}"
        else:
            continue

        changes.append({
            "symbol": symbol, "name": row.get("name"), "rank": rank,
            "type": kind, "detail": detail,
            "score_change": score_change, "rank_change": rank_change,
        })
    order = {
        "Entered priority band": 0, "New priority candidate": 1,
        "Left priority band": 2, "Priority band changed": 3,
        "Setup changed": 4, "Score improved": 5,
        "Score weakened": 6, "Priority rank moved": 7,
    }
    changes.sort(key=lambda x: (order.get(x["type"], 9), -(x.get("score_change") or 0), x["rank"]))
    return changes[:80]


def _build_sector_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        sector = row.get("sector") or "Unclassified"
        if sector == "Unclassified":
            continue
        groups.setdefault(sector, []).append(row)
    result = []
    for sector, members in groups.items():
        result.append({
            "sector": sector,
            "stocks": len(members),
            "average_score": round(sum(float(x.get("score", 0)) for x in members) / len(members), 2),
            "above_ema50": sum(1 for x in members if float(x.get("close") or 0) > float(x.get("ema50") or 0)),
            "breakouts": sum(1 for x in members if x.get("setup") == "Breakout"),
            "pullbacks": sum(1 for x in members if x.get("setup") == "Trend pullback"),
            "strong_rs": sum(1 for x in members if (x.get("relative_strength_ratio_63") or 0) > 1),
        })
    return sorted(result, key=lambda x: (x["average_score"], x["strong_rs"], x["stocks"]), reverse=True)

def _write_simple_report(
    path: Path,
    rows: list[dict[str, Any]],
    highlighted: list[dict[str, Any]],
    metadata: dict[str, Any],
    threshold: int,
) -> None:
    def table(data: list[dict[str, Any]]) -> str:
        cols = [
            ("symbol", "Symbol"), ("market_cap_crore", "Mcap ₹Cr"), ("close", "Close"),
            ("score", "Score"), ("setup", "Setup"), ("rsi14", "RSI"),
            ("volume_ratio_20", "Vol ×"), ("relative_strength_ratio_63", "RS 63d"),
            ("atr14", "ATR"), ("atr_stop_estimate", "ATR stop"),
        ]
        result = "<table><thead><tr>" + "".join(f"<th>{label}</th>" for _, label in cols) + "</tr></thead><tbody>"
        for item in data:
            result += "<tr>" + "".join(
                f"<td>{html.escape(str(item.get(key, '')))}</td>" for key, _ in cols
            ) + "</tr>"
        return result + "</tbody></table>"

    body = (
        "<!doctype html><html><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'>"
        "<title>Books-based India Technical Screener</title>"
        "<style>body{font:14px/1.5 system-ui;margin:28px;color:#202b32;background:#f5f7f8}"
        "main{max-width:1200px;margin:auto}section{background:#fff;border:1px solid #e1e7ea;border-radius:12px;padding:18px;margin:14px 0}"
        "table{width:100%;border-collapse:collapse;font-size:12px}th,td{text-align:left;padding:8px;border-bottom:1px solid #edf0f2}th{background:#f5f7f8}</style>"
        "</head><body><main><h1>Books-based India Technical Screener</h1>"
        f"<p>Run {html.escape(metadata['run_date_ist'])} · Market data {html.escape(str(metadata.get('market_data_date')))} · "
        f"Yahoo NSE equities ≥ ₹5,000 crore · {len(rows)} ranked · {len(highlighted)} highlighted (score ≥ {threshold})</p>"
        "<section><h2>Highlighted candidates</h2>"
        + (table(highlighted) if highlighted else "<p>No candidates met the score threshold.</p>")
        + "</section><section><h2>All ranked candidates</h2>" + table(rows)
        + "</section><p>Research shortlist only. Not a buy/sell instruction. Yahoo screener coverage is not an exchange-certified full NSE security master.</p>"
        "</main></body></html>"
    )
    path.write_text(body, encoding="utf-8")


def _write_dashboard(path: Path, payload: dict[str, Any], threshold: int) -> None:
    embedded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
    embedded = embedded.replace("</", "<\\/")
    template = r"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>India Technical Screener</title>
<style>
:root{color-scheme:light;--bg:#f6f7f8;--paper:#fff;--ink:#18232d;--muted:#65727d;--line:#e4e8eb;--accent:#245c78;--soft:#f0f5f7;--green:#28704e;--amber:#8b641e}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1380px;margin:0 auto;padding:24px}
.top{display:flex;align-items:flex-end;justify-content:space-between;gap:16px;flex-wrap:wrap;padding:10px 0 18px;border-bottom:1px solid var(--line)}
.kicker{font-size:10px;font-weight:750;letter-spacing:.12em;color:var(--accent);text-transform:uppercase}
h1{font-size:30px;line-height:1.15;letter-spacing:-.035em;margin:6px 0}.sub{margin:0;color:var(--muted)}
.meta{font-size:12px;color:var(--muted);text-align:right}
.cards{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:10px;margin:16px 0}
.card,.action-panel,.section{background:var(--paper);border:1px solid var(--line);border-radius:10px}
.card{padding:13px}.label{font-size:10px;color:var(--muted);font-weight:700;letter-spacing:.07em}.value{font-size:24px;font-weight:750;margin-top:3px}
.action-grid{display:grid;grid-template-columns:1.1fr .9fr;gap:10px;margin:10px 0}
.action-panel{padding:14px;min-width:0}.action-panel h2,.section-head h2{font-size:15px;margin:0 0 10px}
.priority-list{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
.priority-item{display:flex;align-items:center;justify-content:space-between;gap:8px;min-width:0;padding:8px 9px;text-align:left;background:#fff;border:1px solid var(--line);border-radius:7px;cursor:pointer}
.priority-item:hover{border-color:var(--accent);background:var(--soft)}.priority-name{font-weight:700;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.priority-meta{font-size:10px;color:var(--muted);white-space:nowrap}
.change-list{display:grid;gap:5px;max-height:245px;overflow:auto}.change-item,.alert-entry{display:flex;justify-content:space-between;align-items:center;gap:8px;padding:7px 0;border-bottom:1px solid var(--line);font-size:12px}
.toolbar{display:flex;gap:7px;flex-wrap:wrap;padding:11px;margin:12px 0;background:#fff;border:1px solid var(--line);border-radius:10px}
input,select,button{font:inherit}.toolbar input,.toolbar select,.alert-row select,.pager select{min-height:36px;padding:7px 9px;border:1px solid #d9e0e4;border-radius:7px;background:#fff;color:var(--ink)}
.toolbar input{flex:1;min-width:190px}.btn{min-height:36px;padding:7px 10px;border:1px solid #d9e0e4;border-radius:7px;background:#fff;color:var(--ink);font-weight:600;cursor:pointer}.btn:hover{border-color:var(--accent);color:var(--accent)}
.section{overflow:hidden}.section-head{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:13px 15px;border-bottom:1px solid var(--line)}.section-head h2{margin:0}.count{font-size:12px;color:var(--muted)}
.tablewrap{max-width:100%;overflow:auto;-webkit-overflow-scrolling:touch}table{width:100%;min-width:940px;border-collapse:collapse;font-size:12px}
th{position:sticky;top:0;padding:10px 9px;background:#f7f9fa;color:#66737d;font-size:10px;letter-spacing:.04em;text-transform:uppercase;text-align:right;white-space:nowrap}
td{padding:10px 9px;border-bottom:1px solid #edf0f2;text-align:right;white-space:nowrap}
th:first-child,td:first-child,th:nth-child(3),td:nth-child(3){text-align:left}
tbody tr{cursor:pointer}tbody tr:hover,tbody tr.selected{background:var(--soft)}.symbol{font-weight:750}
.muted{color:var(--muted);font-size:11px}.badge{display:inline-block;padding:3px 7px;border-radius:5px;background:#eef1f3;color:#52616c;font-size:10px;font-weight:700}.badge.green{background:#edf5ef;color:var(--green)}.badge.amber{background:#faf4e8;color:var(--amber)}
.sector-table{min-width:600px;font-size:11px}.sector-table th,.sector-table td{padding:7px 6px}
.watch-btn{padding:0 5px;border:0;background:transparent;color:#a77920;font-size:17px;cursor:pointer}
.pager{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:10px 12px;border-top:1px solid var(--line)}.pager button:disabled{opacity:.45;cursor:not-allowed}
.detail{display:none;margin-top:12px}.detail.show{display:block}.detailgrid{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:7px}.detailitem{padding:9px;background:#f7f9fa;border-radius:7px;min-width:0}.detailitem span{display:block;color:var(--muted);font-size:10px}.detailitem b{font-size:12px;overflow-wrap:anywhere}
.alert-row{display:flex;align-items:center;gap:8px;flex-wrap:wrap;margin-top:12px;padding-top:11px;border-top:1px solid var(--line)}.alert-list{display:grid;gap:4px}
.chart-panel{margin:12px 0;padding:14px;background:#111c2a;color:#e7edf5;border:1px solid #29384a;border-radius:10px;overflow:hidden}
.chart-top{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap}.chart-symbol{font-size:19px;font-weight:750}.chart-status{color:#9eacc0;font-size:11px}
.chart-controls{display:flex;align-items:center;flex-wrap:wrap;gap:6px;margin:11px 0}.chart-btn{padding:7px 9px;border:1px solid #34445a;border-radius:6px;background:#172438;color:#c4d0dd;font-size:11px;cursor:pointer}.chart-btn.active{background:#294f70;border-color:#5796c6;color:#fff}
.chart-label{margin:0 4px 0 8px;color:#91a1b5;font-size:10px}.chart-check{display:flex;align-items:center;gap:4px;margin-right:5px;color:#b9c5d4;font-size:11px}.chart-select{padding:7px;border:1px solid #34445a;border-radius:6px;background:#172438;color:#dce5ef;font-size:11px}
.chart-pane-title{padding:7px 3px 3px;color:#a8b5c7;font-size:11px}.chart-plot{width:100%;height:390px}.chart-volume{height:95px}.chart-indicator{height:155px}.chart-foot{margin-top:8px;color:#8796aa;font-size:10px;line-height:1.5}.chart-footer-link{color:#9fc6e8}
.notice{margin-top:13px;color:var(--muted);font-size:11px;line-height:1.6}.empty{text-align:center;padding:30px;color:var(--muted)}
@media(max-width:850px){.wrap{padding:15px}.action-grid{grid-template-columns:1fr}.detailgrid{grid-template-columns:repeat(2,minmax(0,1fr))}.meta{text-align:left}.toolbar input{flex:1 1 100%}.toolbar select{flex:1 1 180px}.toolbar .btn{flex:1 1 auto}.pager{justify-content:flex-start;flex-wrap:wrap}.chart-plot{height:310px}}
@media(max-width:520px){.wrap{padding:10px}h1{font-size:26px}.cards{grid-template-columns:repeat(2,minmax(0,1fr));gap:7px}.card{padding:10px}.value{font-size:21px}.priority-list{grid-template-columns:1fr}.priority-meta{font-size:9px}.detailgrid{grid-template-columns:repeat(2,minmax(0,1fr))}.toolbar select,.toolbar .btn{width:100%;flex:1 1 100%}.chart-panel{padding:10px}.chart-plot{height:260px}.chart-volume{height:80px}.chart-indicator{height:135px}.chart-btn{min-height:38px}.chart-select{max-width:100%;min-height:38px}.alert-row{align-items:stretch}}
@media(hover:none){.priority-item,.btn,.chart-btn,.watch-btn{min-height:40px}}
@media print{body{background:#fff}.toolbar,.alert-row{display:none}.wrap{max-width:none;padding:0}.chart-panel{break-inside:avoid}}
</style></head><body><div class="wrap">
<header class="top"><div><div class="kicker">Murphy · Elder · Pring · Daily market screen</div><h1>India Technical Screener</h1><p class="sub">NSE equities with Yahoo Finance market cap ≥ ₹5,000 crore.</p></div>
<div class="meta" id="runmeta">Loading run metadata…</div></header>
<div class="cards">
<div class="card"><div class="label">UNIVERSE ELIGIBLE</div><div class="value" id="universe">—</div></div>
<div class="card"><div class="label">HISTORY SCREENED</div><div class="value" id="screened">—</div></div>
<div class="card"><div class="label">PRIORITY SHORTLIST</div><div class="value" id="highlighted">—</div></div>
<div class="card"><div class="label">DATA FAILURES</div><div class="value" id="failures">—</div></div>
</div>

<div class="action-grid">
<section class="action-panel"><h2>Priority shortlist · Top 15</h2><div class="priority-list" id="priorityList"></div><p class="muted" id="prioritySummary">Strict review shortlist; not an automatic buy list.</p></section>
<section class="action-panel"><h2>What's changed since last publish?</h2><div class="change-list" id="changeList"></div></section>
</div>
<section class="action-panel" style="margin-bottom:12px"><h2>Sector strength</h2><div class="tablewrap"><table class="sector-table"><thead><tr><th style="text-align:left">Sector</th><th>Stocks</th><th>Avg score</th><th>Above EMA50</th><th>Breakouts</th><th>Strong RS</th></tr></thead><tbody id="sectorRows"></tbody></table></div></section>

<section class="action-panel" style="margin-bottom:12px">
  <div style="display:flex;align-items:center;justify-content:space-between;gap:10px">
    <h2>My alerts</h2><button class="btn" id="enableNotifications" type="button">Enable browser notifications</button>
  </div>
  <div class="alert-list" id="alertsList"></div>
  <p class="muted">Alerts are evaluated when this dashboard is open or refreshed; no background push service is used.</p>
</section>
<div class="toolbar">
<input id="search" type="search" placeholder="Search ticker or company"><label class="chart-check" style="color:#495865"><input id="watchlistOnly" type="checkbox"> Watchlist only</label>
<select id="setup"><option value="">All setups</option><option>Breakout</option><option>Trend pullback</option><option>Momentum continuation</option><option>Watch</option></select>
<select id="minscore"><option value="0">Any score</option><option value="5">Score ≥ 5</option><option value="7" selected>Score ≥ 7</option><option value="8">Score ≥ 8</option></select>
<select id="minLiquidity"><option value="0">Any liquidity</option><option value="100000000">Avg traded ≥ ₹10 Cr/day</option><option value="250000000">Avg traded ≥ ₹25 Cr/day</option><option value="500000000">Avg traded ≥ ₹50 Cr/day</option><option value="1000000000">Avg traded ≥ ₹100 Cr/day</option></select>
<select id="extensionFilter"><option value="">Any extension</option><option value="not-stretched">Hide stocks &gt;10% above EMA20</option><option value="near-ema20">Within ±5% of EMA20</option></select>
<select id="sectorFilter"><option value="">All sectors</option></select>
<select id="priorityFilter"><option value="">All priority bands</option><option value="Priority">Priority only</option><option value="Qualified watch">Qualified watch</option><option value="Not shortlisted">Not shortlisted</option></select>
<select id="sort"><option value="priority_score">Sort: Priority score</option><option value="score">Sort: Book score</option><option value="relative_strength_ratio_63">Sort: Relative strength</option><option value="volume_ratio_20">Sort: Volume ratio</option><option value="market_cap_crore">Sort: Market cap</option><option value="rsi14">Sort: RSI</option></select>
<button class="btn" id="downloadFiltered">Download filtered CSV</button><button class="btn" id="downloadAll">Download full CSV</button><button class="btn" onclick="window.print()">Print</button>
</div>
<section class="section"><div class="section-head"><h2>Ranked candidates</h2><span id="resultCount" class="count">—</span></div>
<div class="tablewrap"><table><thead><tr><th>Star</th><th>Symbol</th><th>Priority / 100</th><th>Priority band</th><th>Market cap ₹Cr</th><th>Setup</th><th>Book score / 10</th><th>Close</th><th>RSI 14</th><th>ADX 14</th><th>Volume ×</th><th>Avg traded ₹Cr</th><th>RS 63d</th><th>EMA20 dist.</th><th>ATR stop</th></tr></thead><tbody id="rows"></tbody></table></div><div class="pager"><label class="muted" for="pageSize">Rows</label><select id="pageSize" aria-label="Rows per page"><option>25</option><option selected>50</option><option>100</option></select><span id="pageLabel" class="count">Page 1 of 1</span><button class="btn" id="prevPage" type="button">Previous</button><button class="btn" id="nextPage" type="button">Next</button></div></section>
<section class="card detail" id="detail"><div class="section-head" style="padding:0 0 12px;border:0"><h2 id="detailTitle">Candidate details</h2><span class="count" id="detailDate"></span></div><div id="detailGrid" class="detailgrid"></div><div class="alert-row"><label for="alertRule"><b>Alert for this stock</b></label><select id="alertRule"><option value="">Choose alert rule</option><option value="priority">Enters priority band (82+)</option><option value="top15">Enters top-15 shortlist</option><option value="breakout">Qualified breakout with volume</option><option value="pullback">Qualified trend pullback</option><option value="weakness">Trend deterioration warning</option></select><button class="btn" id="saveAlert" type="button">Save alert</button><button class="btn" id="removeAlert" type="button">Remove alert</button><span class="muted" id="alertState">Alerts are saved in this browser.</span></div></section>
<section class="chart-panel" id="chartPanel" hidden>
  <div class="chart-top"><div><div class="chart-symbol" id="chartSymbol">Select a stock</div><div class="chart-status" id="chartStatus">Choose a stock from the table to load its chart.</div></div><div class="chart-status" id="chartDate"></div></div>
  <div class="chart-status" id="chartOhlc" style="margin-top:8px"></div>
  <div class="chart-controls"><span class="chart-label">CANDLE</span><button class="chart-btn active" data-timeframe="1D">1D</button><button class="chart-btn" data-timeframe="1W">1W</button><button class="chart-btn" data-timeframe="1M">1M</button><span class="chart-label">RANGE</span><button class="chart-btn" data-range="3M">3M</button><button class="chart-btn" data-range="6M">6M</button><button class="chart-btn active" data-range="1Y">1Y</button><button class="chart-btn" data-range="2Y">2Y</button><button class="chart-btn" data-range="ALL">ALL</button></div>
  <div class="chart-controls"><span class="chart-label">OVERLAYS</span>
    <label class="chart-check"><input id="ovEma20" type="checkbox" checked> EMA 20</label>
    <label class="chart-check"><input id="ovEma50" type="checkbox" checked> EMA 50</label>
    <label class="chart-check"><input id="ovEma200" type="checkbox"> EMA 200</label>
    <label class="chart-check"><input id="ovBollinger" type="checkbox"> Bollinger</label>
    <label class="chart-check"><input id="ovVwap" type="checkbox"> Rolling VWAP</label>
    <span class="chart-label">LOWER INDICATOR</span>
    <select id="indicatorSelect" class="chart-select"><option>RSI</option><option>MACD</option><option>ADX</option><option>Stochastic</option><option>ATR</option><option>OBV</option><option>MFI</option><option>KST</option></select>
  </div>
  <div class="chart-pane-title">Price · Candlesticks and overlays</div><div id="priceChart" class="chart-plot"></div>
  <div class="chart-pane-title">Volume · Up/down volume and 20-period average</div><div id="volumeChart" class="chart-volume"></div>
  <div class="chart-pane-title" id="indicatorTitle">RSI indicator</div><div id="indicatorChart" class="chart-indicator"></div>
  <p class="chart-foot">Historical daily OHLCV from Yahoo Finance. 1W and 1M candles are aggregated from daily data. Indicators are locally calculated for the selected candle interval. This is not a real-time exchange feed. TradingView Lightweight Charts™ · <a class="chart-footer-link" href="https://www.tradingview.com/" target="_blank" rel="noopener">TradingView</a>.</p>
</section>

<p class="notice">* Quantity is generated only when account equity has been configured. ATR stop is indicative, not an order or guaranteed execution price. A score is a checklist count, not a probability of profit. The universe is limited to Yahoo Finance screener results and is not an exchange-certified complete NSE universe. Data from Yahoo Finance via yfinance; apply provider terms and validate rules before use.</p>
</div>
<script id="payload" type="application/json">__DATA__</script>
<script src="assets/lightweight-charts.standalone.production.js"></script>
<script src="assets/chart-app.js"></script>
<script>
const data=JSON.parse(document.getElementById('payload').textContent),$=id=>document.getElementById(id);
const rows=data.ranked||[],meta=data.metadata||{};
const fmt=(v,d=2)=>v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString(undefined,{minimumFractionDigits:d,maximumFractionDigits:d});
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
$('runmeta').textContent=`Run ${meta.run_date_ist||'—'} · Market data ${meta.market_data_date||'—'} · Benchmark ${meta.benchmark||'—'}`;
$('universe').textContent=fmt(meta.universe_eligible,0);$('screened').textContent=fmt(meta.ranked_rows,0);
$('highlighted').textContent=fmt(meta.priority_count??0,0);$('failures').textContent=fmt(meta.history_failed,0);
let current=[],currentPage=1;
const watchKey="booksScreenerWatchlistV1";
function getWatchlist(){try{return new Set(JSON.parse(localStorage.getItem(watchKey)||"[]"))}catch(_){return new Set()}}
function setWatchlist(items){localStorage.setItem(watchKey,JSON.stringify(Array.from(items)))}
function toggleWatch(symbol){const set=getWatchlist();if(set.has(symbol))set.delete(symbol);else set.add(symbol);setWatchlist(set);render();renderActionCentre()}
function renderActionCentre(){
 const top=rows.filter(r=>r.priority_status==="Priority").slice(0,15),list=$("priorityList");
 $("prioritySummary").textContent=(meta.priority_count||0)+" stocks currently pass the priority gates; showing up to 15 for review. This is not a buy list.";
 list.innerHTML=top.length?top.map(r=>'<button class="priority-item" data-open="'+esc(r.symbol)+'"><span class="priority-name">'+esc(r.symbol)+'</span><span class="priority-meta">'+fmt(r.priority_score,1)+'/100 · '+esc(r.setup)+' · book '+fmt(r.score,0)+'/10</span></button>').join(""):'<div class="muted">No priority candidates in this snapshot.</div>';
 const changes=data.changes||[];
 $("changeList").innerHTML=changes.length?changes.slice(0,16).map(x=>'<div class="change-item"><span><b>'+esc(x.symbol)+'</b><br><span class="muted">'+esc(x.detail)+'</span></span><span class="badge">'+esc(x.type)+'</span></div>').join(""):'<div class="muted">Change tracking will populate after the next successful published run with a previous snapshot available.</div>';
 const sectors=data.sectors||[];
 const sectorSelect=$("sectorFilter"),selectedSector=sectorSelect.value;
 sectorSelect.innerHTML='<option value="">All sectors</option>'+sectors.filter(x=>x.sector&&x.sector!=="Unclassified").map(x=>'<option value="'+esc(x.sector)+'">'+esc(x.sector)+'</option>').join("");
 sectorSelect.value=selectedSector;
 $("sectorRows").innerHTML=sectors.length?sectors.slice(0,15).map(x=>'<tr><td style="text-align:left">'+esc(x.sector)+'</td><td>'+fmt(x.stocks,0)+'</td><td>'+fmt(x.average_score,1)+'</td><td>'+fmt(x.above_ema50,0)+'</td><td>'+fmt(x.breakouts,0)+'</td><td>'+fmt(x.strong_rs,0)+'</td></tr>').join(""):'<tr><td colspan="6">Sector data is not present in the current Yahoo Finance screener response. No sector ranks are shown rather than guessing classifications.</td></tr>';
}
$("priorityList").addEventListener("click",event=>{const b=event.target.closest("[data-open]");if(b){showDetail(b.dataset.open);window.StockChartPanel?.load(b.dataset.open)}});


const alertKey="booksScreenerAlertsV1";
let selectedSymbol=null;
function getAlertRules(){
 try{
   const rules=JSON.parse(localStorage.getItem(alertKey)||"{}");
   const migrated={};
   for(const [symbol,rule] of Object.entries(rules)){
     migrated[symbol]=({score8:"priority",adx25:"weakness",below50:"weakness"})[rule]||rule;
   }
   return migrated;
 }catch(_){return {}}
}
function setAlertRules(value){localStorage.setItem(alertKey,JSON.stringify(value))}
function alertLabel(rule){
 const labels={priority:"Priority score ≥ 82",top15:"Top-15 priority shortlist",breakout:"Qualified breakout with volume",pullback:"Qualified trend pullback",weakness:"Trend deterioration"};
 return labels[rule]||rule;
}
function alertTriggered(row,rule){
 if(!row)return false;
 const rank=rows.findIndex(x=>x.symbol===row.symbol)+1;
 if(rule==="priority")return row.priority_status==="Priority"&&Number(row.priority_score)>=Number(meta.priority_threshold||82);
 if(rule==="breakout")return row.priority_eligible&&row.setup==="Breakout"&&Number(row.volume_ratio_20)>=1.5;
 if(rule==="top15")return row.priority_status==="Priority"&&row.priority_rank!=null&&Number(row.priority_rank)<=15;
 if(rule==="pullback")return row.priority_eligible&&row.setup==="Trend pullback";
 if(rule==="weakness")return Number(row.close)<Number(row.ema50)&&Number(row.minus_di14)>Number(row.plus_di14)&&Number(row.adx14)>=20;
 return false;
}
function renderAlerts(){
 const rules=getAlertRules(),entries=Object.entries(rules),activeState={},matches=[];
 let priorState={};
 try{priorState=JSON.parse(localStorage.getItem("booksScreenerAlertStateV1")||"{}")}catch(_){}
 for(const item of entries){
   const row=rows.find(x=>x.symbol===item[0]),active=alertTriggered(row,item[1]);
   const id=item[0]+":"+item[1];
   activeState[id]=active;
   if(active)matches.push({symbol:item[0],rule:item[1],id});
 }
 $("alertsList").innerHTML=entries.length?entries.map(item=>{
   const active=matches.some(x=>x.symbol===item[0]);
   return '<div class="alert-entry"><span><b>'+esc(item[0])+'</b> · '+esc(alertLabel(item[1]))+'</span><span class="badge '+(active?'green':'')+'">'+(active?'Triggered':'Watching')+'</span></div>';
 }).join(""):'<div class="muted">No alerts set. Open a stock and choose an alert rule.</div>';
 if(typeof Notification!=="undefined"&&Notification.permission==="granted"){
   for(const match of matches){
     if(!priorState[match.id])new Notification("Stock screener alert · "+match.symbol,{body:alertLabel(match.rule)});
   }
 }
 localStorage.setItem("booksScreenerAlertStateV1",JSON.stringify(activeState));
}

function render(){
 const q=$('search').value.toLowerCase().trim(),setup=$('setup').value,min=Number($('minscore').value),sort=$('sort').value,watch=getWatchlist(),minLiquidity=Number($('minLiquidity').value),extension=$('extensionFilter').value,sector=$('sectorFilter').value,priorityBand=$('priorityFilter').value;
 current=rows.filter(r=>(!q||(r.symbol+' '+(r.name||'')).toLowerCase().includes(q))&&(!setup||r.setup===setup)&&Number(r.score)>=min&&(!$('watchlistOnly').checked||watch.has(r.symbol))&&Number(r.average_daily_traded_value_20_inr||0)>=minLiquidity&&(!sector||r.sector===sector)&&(!priorityBand||r.priority_status===priorityBand)&&(extension!=='not-stretched'||Number(r.distance_ema20_pct??0)<=10)&&(extension!=='near-ema20'||Math.abs(Number(r.distance_ema20_pct??999))<=5));
 const bandRank={"Priority":3,"Qualified watch":2,"Not shortlisted":1};
 current.sort((a,b)=>(bandRank[b.priority_status||"Not shortlisted"]-bandRank[a.priority_status||"Not shortlisted"])||(Number(b[sort]??-Infinity)-Number(a[sort]??-Infinity))||String(a.symbol).localeCompare(String(b.symbol)));
 const pageSize=Number($('pageSize').value)||50,pageCount=Math.max(1,Math.ceil(current.length/pageSize));
 currentPage=Math.min(Math.max(1,currentPage),pageCount);
 const start=(currentPage-1)*pageSize,pageRows=current.slice(start,start+pageSize);
 $('resultCount').textContent=`${current.length} matches · ${rows.length} symbols total`;
 $('pageLabel').textContent=`Page ${currentPage} of ${pageCount}`;
 $('prevPage').disabled=currentPage<=1;$('nextPage').disabled=currentPage>=pageCount;
 $('rows').innerHTML=pageRows.length?pageRows.map(r=>'<tr data-symbol="'+esc(r.symbol)+'"><td><button class="watch-btn" data-watch="'+esc(r.symbol)+'" title="Toggle watchlist">'+(watch.has(r.symbol)?'★':'☆')+'</button></td><td><span class="symbol">'+esc(r.symbol)+'</span><div class="muted">'+esc(r.name||'')+'</div></td><td><b>'+fmt(r.priority_score,1)+'</b></td><td><span class="badge '+(r.priority_status==='Priority'?'green':r.priority_status==='Qualified watch'?'amber':'')+'">'+esc(r.priority_status||'Not shortlisted')+'</span></td><td>'+fmt(r.market_cap_crore,0)+'</td><td><span class="badge '+(r.setup==='Breakout'||r.setup==='Trend pullback'?'green':r.setup==='Momentum continuation'?'amber':'')+'">'+esc(r.setup)+'</span></td><td><b>'+fmt(r.score,0)+'/'+fmt(r.score_max,0)+'</b></td><td>'+fmt(r.close)+'</td><td>'+fmt(r.rsi14,1)+'</td><td>'+fmt(r.adx14,1)+'</td><td>'+fmt(r.volume_ratio_20,2)+'×</td><td>'+fmt((r.average_daily_traded_value_20_inr||0)/10000000,1)+'</td><td>'+fmt(r.relative_strength_ratio_63,3)+'×</td><td>'+fmt(r.distance_ema20_pct,1)+'%</td><td>'+fmt(r.atr_stop_estimate)+'</td></tr>').join(''):'<tr><td colspan="15"><div class="empty">No rows match these filters.</div></td></tr>';
}
$('rows').addEventListener('click',event=>{const star=event.target.closest('[data-watch]');if(star){event.stopPropagation();toggleWatch(star.dataset.watch);return}const tr=event.target.closest('tr[data-symbol]');if(tr){showDetail(tr.dataset.symbol);window.StockChartPanel?.load(tr.dataset.symbol)}});
function showDetail(symbol){
 const r=rows.find(x=>x.symbol===symbol);if(!r)return;
 selectedSymbol=symbol;$('alertRule').value=getAlertRules()[symbol]||'';$('alertState').textContent=getAlertRules()[symbol]?'Alert saved in this browser.':'No alert saved for this stock.';
 $('detail').classList.add('show');$('detailTitle').textContent=`${r.symbol} · ${r.name||''}`;$('detailDate').textContent=`As of ${r.date||'—'}`;
 const b=r.score_breakdown||{},items=[
 ['Priority status',`${r.priority_status||'Not shortlisted'} · ${fmt(r.priority_score,1)}/100`],['Original book score',`${fmt(r.score,0)}/10`],['Why it qualified',Array.isArray(r.priority_reasons)&&r.priority_reasons.length?r.priority_reasons.join('; '):'One or more priority gates not met'],['Risk flags',Array.isArray(r.priority_risk_flags)&&r.priority_risk_flags.length?r.priority_risk_flags.join('; '):'No current rule-based flags'],['Market cap',`₹${fmt(r.market_cap_crore,0)} Cr`],['Trend score',`${fmt(b.trend,0)} / 3`],['Momentum score',`${fmt(b.momentum,0)} / 2`],['Participation score',`${fmt(b.participation,0)} / 2`],
 ['Relative strength',r.relative_strength_ratio_63===null?'Unavailable':`${fmt(r.relative_strength_ratio_63,3)}× vs NIFTY`],['Price structure',`${fmt(b.price_structure,0)} / 2`],
 ['Weekly trend',r.weekly_bull?'Positive':'Not positive'],['OBV',r.obv_rising_20?'Rising':'Not rising'],
 ['Breakout',r.breakout_20d?'Above prior 20-day high':'No'],['EMA20 pullback',r.pullback_ema20?'Yes':'No'],
 ['MACD histogram',fmt(r.macd_histogram,4)],['KST / signal',`${fmt(r.kst,2)} / ${fmt(r.kst_signal,2)}`],
 ['ATR stop estimate',fmt(r.atr_stop_estimate)],['ADX 14',fmt(r.adx14,1)],['+DI / −DI',fmt(r.plus_di14,1)+' / '+fmt(r.minus_di14,1)],['Average traded value 20d','₹'+fmt((r.average_daily_traded_value_20_inr||0)/10000000,1)+' Cr/day'],['Distance from EMA20',fmt(r.distance_ema20_pct,1)+'%'],['Distance from EMA50',fmt(r.distance_ema50_pct,1)+'%'],['Distance from EMA200',fmt(r.distance_ema200_pct,1)+'%'],['Sector / industry',(r.sector||'Unknown')+' / '+(r.industry||'Unknown')],['Estimated quantity',r.estimated_quantity===null?'Not configured':fmt(r.estimated_quantity,0)]
 ];
 $('detailGrid').innerHTML=items.map(([k,v])=>`<div class="detailitem"><span>${esc(k)}</span><b>${esc(v)}</b></div>`).join('');
 $('detail').scrollIntoView({behavior:'smooth',block:'nearest'});
}
function csvValue(v){if(v===null||v===undefined)return '';let x=typeof v==='object'?JSON.stringify(v):String(v);if(/^[\s]*[=+\-@]/.test(x))x="'"+x;return '"'+x.replaceAll('"','""')+'"'}
function download(list,name){
 if(!list.length){alert('No rows to export.');return}
 const keys=Object.keys(list[0]),csv=[keys.map(csvValue).join(','),...list.map(r=>keys.map(k=>csvValue(r[k])).join(','))].join('\n');
 const u=URL.createObjectURL(new Blob([csv],{type:'text/csv;charset=utf-8'})),a=document.createElement('a');a.href=u;a.download=name;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000);
}
let searchTimer;
$('search').addEventListener('input',()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{currentPage=1;render()},120)});
['setup','minscore','sort','minLiquidity','extensionFilter','sectorFilter','priorityFilter'].forEach(id=>$(id).addEventListener('change',()=>{currentPage=1;render()}));
$('pageSize').addEventListener('change',()=>{currentPage=1;render()});
$('watchlistOnly').addEventListener('change',()=>{currentPage=1;render()});
$('prevPage').addEventListener('click',()=>{currentPage=Math.max(1,currentPage-1);render()});
$('nextPage').addEventListener('click',()=>{currentPage+=1;render()});
$('downloadFiltered').addEventListener('click',()=>download(current,'screened_candidates.csv'));
$('downloadAll').addEventListener('click',()=>download(rows,'all_ranked_stocks.csv'));
$('saveAlert').addEventListener('click',()=>{if(!selectedSymbol)return;const rule=$('alertRule').value;if(!rule){$('alertState').textContent='Choose an alert rule first.';return}const rules=getAlertRules();rules[selectedSymbol]=rule;setAlertRules(rules);$('alertState').textContent='Alert saved in this browser.';renderAlerts()});
$('removeAlert').addEventListener('click',()=>{if(!selectedSymbol)return;const rules=getAlertRules();delete rules[selectedSymbol];setAlertRules(rules);$('alertRule').value='';$('alertState').textContent='Alert removed.';renderAlerts()});
$('enableNotifications').addEventListener('click',async()=>{if(!('Notification' in window)){$('alertsList').textContent='Browser notifications are not supported.';return}const permission=await Notification.requestPermission();$('enableNotifications').textContent=permission==='granted'?'Notifications enabled':'Notifications not enabled';renderAlerts()});
renderActionCentre();render();renderAlerts();
</script></body></html>"""
    path.write_text(template.replace("__DATA__", embedded), encoding="utf-8")
