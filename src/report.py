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
    old_rank = {row.get("symbol"): i + 1 for i, row in enumerate(previous_rows)}
    old_by_symbol = {row.get("symbol"): row for row in previous_rows}
    changes: list[dict[str, Any]] = []
    for rank, row in enumerate(rows, start=1):
        symbol = row.get("symbol")
        old = old_by_symbol.get(symbol)
        if old is None:
            changes.append({
                "symbol": symbol, "name": row.get("name"), "rank": rank,
                "type": "Newly tracked", "detail": "First appearance in the published comparison snapshot",
                "score_change": None, "rank_change": None,
            })
            continue
        score_change = int(row.get("score", 0)) - int(old.get("score", 0))
        prior_rank = old_rank.get(symbol)
        rank_change = prior_rank - rank if prior_rank is not None else None
        setup_changed = row.get("setup") != old.get("setup")
        if score_change == 0 and not setup_changed and (rank_change is None or abs(rank_change) < 5):
            continue
        if setup_changed:
            kind = "Setup changed"
            detail = f"{old.get('setup', 'Unknown')} → {row.get('setup', 'Unknown')}"
        elif score_change:
            kind = "Score improved" if score_change > 0 else "Score weakened"
            detail = f"Score {old.get('score')} → {row.get('score')}"
        else:
            kind = "Rank moved"
            detail = f"Rank {prior_rank} → {rank}"
        changes.append({
            "symbol": symbol, "name": row.get("name"), "rank": rank,
            "type": kind, "detail": detail,
            "score_change": score_change, "rank_change": rank_change,
        })
    order = {"Setup changed": 0, "Score improved": 1, "Newly tracked": 2, "Score weakened": 3, "Rank moved": 4}
    changes.sort(key=lambda x: (order.get(x["type"], 9), -(x.get("score_change") or 0), x["rank"]))
    return changes[:80]


def _build_sector_summary(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        sector = row.get("sector") or "Unclassified"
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
:root{--bg:#f5f7f8;--paper:#fff;--ink:#1c2932;--muted:#65737e;--line:#e1e7eb;--blue:#285f78;--soft:#edf4f7;--green:#2d7253;--amber:#946c25}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 Inter,system-ui,-apple-system,"Segoe UI",sans-serif}
.wrap{max-width:1450px;margin:auto;padding:26px}.top{display:flex;justify-content:space-between;align-items:flex-end;gap:18px;flex-wrap:wrap}
.kicker{font-size:10px;font-weight:800;letter-spacing:.14em;color:var(--blue);text-transform:uppercase}
h1{font-size:34px;line-height:1.1;letter-spacing:-.04em;margin:8px 0}.sub{color:var(--muted);margin:0}
.meta{color:var(--muted);font-size:12px;text-align:right}.cards{display:grid;grid-template-columns:repeat(4,1fr);gap:10px;margin:20px 0}
.card{background:var(--paper);border:1px solid var(--line);border-radius:12px;padding:15px}.label{font-size:10px;color:var(--muted);font-weight:750;letter-spacing:.08em}.value{font-size:25px;font-weight:780;margin-top:5px}
.toolbar{display:flex;gap:8px;flex-wrap:wrap;background:#fff;border:1px solid var(--line);border-radius:12px;padding:12px;margin-bottom:12px}
input,select,button{font:inherit}.toolbar input,.toolbar select{border:1px solid var(--line);border-radius:8px;padding:9px 10px;background:#fff;color:var(--ink)}
.toolbar input{flex:1;min-width:190px}.btn{border:1px solid var(--line);border-radius:8px;padding:9px 11px;background:#fff;color:var(--ink);font-weight:650;cursor:pointer}.btn:hover{border-color:var(--blue);color:var(--blue)}
.section{background:#fff;border:1px solid var(--line);border-radius:12px;overflow:hidden}.section-head{display:flex;justify-content:space-between;gap:10px;align-items:center;padding:14px 16px;border-bottom:1px solid var(--line)}
.section-head h2{font-size:15px;margin:0}.count{font-size:12px;color:var(--muted)}.tablewrap{overflow:auto}table{width:100%;border-collapse:collapse;min-width:940px;font-size:12px}
th{background:#f8fafb;color:#687681;font-size:10px;letter-spacing:.06em;text-transform:uppercase;text-align:right;padding:11px 10px;white-space:nowrap;position:sticky;top:0}
td{padding:11px 10px;border-bottom:1px solid #edf0f2;text-align:right;white-space:nowrap}th:first-child,td:first-child,th:nth-child(3),td:nth-child(3){text-align:left}
tbody tr{cursor:pointer}tbody tr:hover,tbody tr.selected{background:var(--soft)}.symbol{font-weight:800}.muted{color:var(--muted);font-size:11px}
.badge{display:inline-block;border-radius:20px;padding:3px 7px;background:#eef1f3;color:#52616c;font-size:10px;font-weight:700}.badge.green{background:#edf6f0;color:var(--green)}.badge.amber{background:#fbf5e8;color:var(--amber)}
.detail{display:none;margin-top:12px}.detail.show{display:block}.detailgrid{display:grid;grid-template-columns:repeat(4,1fr);gap:8px}.detailitem{background:#f7f9fa;border-radius:8px;padding:10px}.detailitem span{display:block;color:var(--muted);font-size:10px}.detailitem b{font-size:13px}
.notice{margin-top:14px;color:var(--muted);font-size:11px;line-height:1.6}.empty{text-align:center;padding:32px;color:var(--muted)}
.pager{display:flex;align-items:center;justify-content:flex-end;gap:8px;padding:10px 12px;border-top:1px solid var(--line);background:#fff}.pager button:disabled{opacity:.45;cursor:not-allowed}.pager select{border:1px solid var(--line);border-radius:8px;padding:7px;background:#fff;color:var(--ink)}
@media(max-width:800px){.wrap{padding:14px}.cards{grid-template-columns:repeat(2,1fr)}.detailgrid{grid-template-columns:repeat(2,1fr)}.meta{text-align:left}}
@media print{body{background:#fff}.toolbar{display:none}.wrap{padding:0}}
</style></head><body><div class="wrap">
<header class="top"><div><div class="kicker">Murphy · Elder · Pring · Daily market screen</div><h1>India Technical Screener</h1><p class="sub">NSE equities with Yahoo Finance market cap ≥ ₹5,000 crore.</p></div>
<div class="meta" id="runmeta">Loading run metadata…</div></header>
<div class="cards">
<div class="card"><div class="label">UNIVERSE ELIGIBLE</div><div class="value" id="universe">—</div></div>
<div class="card"><div class="label">HISTORY SCREENED</div><div class="value" id="screened">—</div></div>
<div class="card"><div class="label">HIGHLIGHTED</div><div class="value" id="highlighted">—</div></div>
<div class="card"><div class="label">DATA FAILURES</div><div class="value" id="failures">—</div></div>
</div>
<div class="toolbar">
<input id="search" type="search" placeholder="Search ticker or company">
<select id="setup"><option value="">All setups</option><option>Breakout</option><option>Trend pullback</option><option>Momentum continuation</option><option>Watch</option></select>
<select id="minscore"><option value="0">Any score</option><option value="5" selected>Score ≥ 5</option><option value="7">Score ≥ 7</option><option value="8">Score ≥ 8</option></select>
<select id="sort"><option value="score">Sort: Score</option><option value="relative_strength_ratio_63">Sort: Relative strength</option><option value="volume_ratio_20">Sort: Volume ratio</option><option value="market_cap_crore">Sort: Market cap</option><option value="rsi14">Sort: RSI</option></select>
<button class="btn" id="downloadFiltered">Download filtered CSV</button><button class="btn" id="downloadAll">Download full CSV</button><button class="btn" onclick="window.print()">Print</button>
</div>
<section class="section"><div class="section-head"><h2>Ranked candidates</h2><span id="resultCount" class="count">—</span></div>
<div class="tablewrap"><table><thead><tr><th>Symbol</th><th>Market cap ₹Cr</th><th>Setup</th><th>Score</th><th>Close</th><th>RSI 14</th><th>Volume ×</th><th>RS 63d</th><th>ATR 14</th><th>ATR stop</th><th>Qty*</th></tr></thead><tbody id="rows"></tbody></table></div><div class="pager"><label class="muted" for="pageSize">Rows</label><select id="pageSize" aria-label="Rows per page"><option>25</option><option selected>50</option><option>100</option></select><span id="pageLabel" class="count">Page 1 of 1</span><button class="btn" id="prevPage" type="button">Previous</button><button class="btn" id="nextPage" type="button">Next</button></div></section>
<section class="card detail" id="detail"><div class="section-head" style="padding:0 0 12px;border:0"><h2 id="detailTitle">Candidate details</h2><span class="count" id="detailDate"></span></div><div id="detailGrid" class="detailgrid"></div></section>
<p class="notice">* Quantity is generated only when account equity has been configured. ATR stop is indicative, not an order or guaranteed execution price. A score is a checklist count, not a probability of profit. The universe is limited to Yahoo Finance screener results and is not an exchange-certified complete NSE universe. Data from Yahoo Finance via yfinance; apply provider terms and validate rules before use.</p>
</div>
<script id="payload" type="application/json">__DATA__</script>
<script>
const data=JSON.parse(document.getElementById('payload').textContent),$=id=>document.getElementById(id);
const rows=data.ranked||[],meta=data.metadata||{};
const fmt=(v,d=2)=>v===null||v===undefined||!Number.isFinite(Number(v))?'—':Number(v).toLocaleString(undefined,{minimumFractionDigits:d,maximumFractionDigits:d});
const esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
$('runmeta').textContent=`Run ${meta.run_date_ist||'—'} · Market data ${meta.market_data_date||'—'} · Benchmark ${meta.benchmark||'—'}`;
$('universe').textContent=fmt(meta.universe_eligible,0);$('screened').textContent=fmt(meta.ranked_rows,0);
$('highlighted').textContent=fmt((data.highlighted||[]).length,0);$('failures').textContent=fmt(meta.history_failed,0);
let current=[],currentPage=1;
function render(){
 const q=$('search').value.toLowerCase().trim(),setup=$('setup').value,min=Number($('minscore').value),sort=$('sort').value;
 current=rows.filter(r=>(!q||`${r.symbol} ${r.name||''}`.toLowerCase().includes(q))&&(!setup||r.setup===setup)&&Number(r.score)>=min);
 current.sort((a,b)=>(Number(b[sort]??-Infinity)-Number(a[sort]??-Infinity))||String(a.symbol).localeCompare(String(b.symbol)));
 const pageSize=Number($('pageSize').value)||50,pageCount=Math.max(1,Math.ceil(current.length/pageSize));
 currentPage=Math.min(Math.max(1,currentPage),pageCount);
 const start=(currentPage-1)*pageSize,pageRows=current.slice(start,start+pageSize);
 $('resultCount').textContent=`${current.length} matches · ${rows.length} symbols total`;
 $('pageLabel').textContent=`Page ${currentPage} of ${pageCount}`;
 $('prevPage').disabled=currentPage<=1;$('nextPage').disabled=currentPage>=pageCount;
 $('rows').innerHTML=pageRows.length?pageRows.map(r=>`<tr data-symbol="${esc(r.symbol)}"><td><span class="symbol">${esc(r.symbol)}</span><div class="muted">${esc(r.name||'')}</div></td><td>${fmt(r.market_cap_crore,0)}</td><td><span class="badge ${r.setup==='Breakout'||r.setup==='Trend pullback'?'green':r.setup==='Momentum continuation'?'amber':''}">${esc(r.setup)}</span></td><td><b>${fmt(r.score,0)}/${fmt(r.score_max,0)}</b></td><td>${fmt(r.close)}</td><td>${fmt(r.rsi14,1)}</td><td>${fmt(r.volume_ratio_20,2)}×</td><td>${fmt(r.relative_strength_ratio_63,3)}×</td><td>${fmt(r.atr14)}</td><td>${fmt(r.atr_stop_estimate)}</td><td>${r.estimated_quantity===null?'—':fmt(r.estimated_quantity,0)}</td></tr>`).join(''):'<tr><td colspan="11"><div class="empty">No rows match these filters.</div></td></tr>';
}
$('rows').addEventListener('click',event=>{const tr=event.target.closest('tr[data-symbol]');if(tr)showDetail(tr.dataset.symbol)});
function showDetail(symbol){
 const r=rows.find(x=>x.symbol===symbol);if(!r)return;
 $('detail').classList.add('show');$('detailTitle').textContent=`${r.symbol} · ${r.name||''}`;$('detailDate').textContent=`As of ${r.date||'—'}`;
 const b=r.score_breakdown||{},items=[
 ['Market cap',`₹${fmt(r.market_cap_crore,0)} Cr`],['Trend score',`${fmt(b.trend,0)} / 3`],['Momentum score',`${fmt(b.momentum,0)} / 2`],['Participation score',`${fmt(b.participation,0)} / 2`],
 ['Relative strength',r.relative_strength_ratio_63===null?'Unavailable':`${fmt(r.relative_strength_ratio_63,3)}× vs NIFTY`],['Price structure',`${fmt(b.price_structure,0)} / 2`],
 ['Weekly trend',r.weekly_bull?'Positive':'Not positive'],['OBV',r.obv_rising_20?'Rising':'Not rising'],
 ['Breakout',r.breakout_20d?'Above prior 20-day high':'No'],['EMA20 pullback',r.pullback_ema20?'Yes':'No'],
 ['MACD histogram',fmt(r.macd_histogram,4)],['KST / signal',`${fmt(r.kst,2)} / ${fmt(r.kst_signal,2)}`],
 ['ATR stop estimate',fmt(r.atr_stop_estimate)],['Estimated quantity',r.estimated_quantity===null?'Not configured':fmt(r.estimated_quantity,0)]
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
['setup','minscore','sort'].forEach(id=>$(id).addEventListener('change',()=>{currentPage=1;render()}));
$('pageSize').addEventListener('change',()=>{currentPage=1;render()});
$('prevPage').addEventListener('click',()=>{currentPage=Math.max(1,currentPage-1);render()});
$('nextPage').addEventListener('click',()=>{currentPage+=1;render()});
$('downloadFiltered').addEventListener('click',()=>download(current,'screened_candidates.csv'));
$('downloadAll').addEventListener('click',()=>download(rows,'all_ranked_stocks.csv'));
render();
</script></body></html>"""
    path.write_text(template.replace("__DATA__", embedded), encoding="utf-8")
