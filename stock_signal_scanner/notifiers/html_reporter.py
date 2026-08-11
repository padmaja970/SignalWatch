"""Generate a pivot-table HTML report: rows = tickers, columns = runs.

Each call rebuilds the page from all stored watchlist runs for the day.
Idempotent.
"""

from __future__ import annotations

import html
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from stock_signal_scanner.config import CST, PROJECT_ROOT, Settings

DISCLAIMER = "For research/watchlist purposes only. Not financial advice."


def generate_html_report(settings: Settings) -> str:
    """Generate dated + latest HTML reports under ``logs/``."""
    db_path = Path(settings.database_path)
    if not db_path.exists():
        return ""

    now_cst = datetime.now(CST)
    date_str = now_cst.strftime("%Y-%m-%d")

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    runs = _fetch_runs(conn, date_str)
    conn.close()

    html_content = _render_html(runs, date_str)

    logs_dir = PROJECT_ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    dated_path = logs_dir / f"watchlist_{date_str}.html"
    dated_path.write_text(html_content, encoding="utf-8")

    latest_path = logs_dir / "watchlist.html"
    latest_path.write_text(html_content, encoding="utf-8")

    return str(dated_path.resolve())


# ---------------------------------------------------------------------------
# Data fetching
# ---------------------------------------------------------------------------

def _fetch_runs(conn: sqlite3.Connection, date_str: str) -> list[dict]:
    """Fetch watchlist runs for a given CST date, newest first."""
    rows = conn.execute(
        "SELECT run_id, generated_at, top_n, signals_json FROM watchlists"
    ).fetchall()

    parsed: list[tuple[datetime, dict]] = []
    for row in rows:
        generated_at = row["generated_at"]
        if not _is_cst_date(generated_at, date_str):
            continue
        dt = _parse_dt_obj(generated_at)
        signals = json.loads(row["signals_json"])
        parsed.append((dt, {
            "run_id": row["run_id"],
            "generated_at": _format_dt(dt),
            "short_time": dt.strftime("%H:%M"),
            "top_n": row["top_n"],
            "signals": signals,
        }))

    parsed.sort(key=lambda x: x[0], reverse=True)
    return [run for _, run in parsed]


def _is_cst_date(iso: str, date_str: str) -> bool:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return False
    cst_date = dt.astimezone(CST).strftime("%Y-%m-%d")
    return cst_date == date_str


def _parse_dt_obj(iso: str) -> datetime:
    try:
        dt = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except (ValueError, TypeError):
        return datetime.now(CST)
    return dt.astimezone(CST)


def _format_dt(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M CST")


# ---------------------------------------------------------------------------
# Pivot table builder
# ---------------------------------------------------------------------------

def _build_pivot(runs: list[dict]) -> tuple[list[str], dict[str, dict]]:
    """Build pivot: tickers -> {run_time -> signal_data}.

    Run times are ordered oldest first (07:03, 09:03, ...) so columns
    read left-to-right chronologically.
    """
    run_times = [run["short_time"] for run in runs[::-1]]  # reverse: oldest first
    ticker_map: dict[str, dict] = {}

    for run in runs:
        t = run["short_time"]
        for sig in run["signals"]:
            ticker = sig.get("ticker", "")
            if ticker not in ticker_map:
                ticker_map[ticker] = {
                    "company_name": sig.get("company_name", ""),
                    "cells": {},
                }
            change = sig.get("daily_change_pct")
            change_str = f"{change:+.1f}%" if change is not None else "n/a"
            ai = sig.get("ai_confidence", "n/a")
            ticker_map[ticker]["cells"][t] = {
                "score": sig.get("score", 0),
                "price": sig.get("price"),
                "change_str": change_str,
                "change_val": change,
                "ai": ai,
                "themes": sig.get("themes", []),
                "reason": sig.get("reason", ""),
                "ai_summary": sig.get("ai_summary", ""),
            }

    return run_times, ticker_map


# ---------------------------------------------------------------------------
# HTML rendering
# ---------------------------------------------------------------------------

def _escape(text) -> str:
    return html.escape(str(text), quote=True)


def _ai_class(confidence: str) -> str:
    key = str(confidence).strip().lower()
    if key == "high":
        return "ai-high"
    if key == "medium":
        return "ai-med"
    if key == "low":
        return "ai-low"
    return "ai-na"


def _render_cell(cell: dict | None) -> str:
    if cell is None:
        return '<td class="cell-empty">-</td>'
    price = f"${cell['price']:,.2f}" if cell['price'] is not None else "n/a"
    change_cls = "change-pos" if (cell['change_val'] or 0) >= 0 else "change-neg"
    return f"""\
<td class="cell">
  <div class="cell-score">{cell['score']:.1f}</div>
  <div class="cell-price">{price}</div>
  <div class="cell-change {change_cls}">{cell['change_str']}</div>
  <div class="cell-ai {_ai_class(cell['ai'])}">{_escape(cell['ai'])}</div>
</td>"""


def _render_detail_row(ticker: str, data: dict, run_times: list[str]) -> str:
    """Expandable detail row with all run data."""
    sections = []
    for t in run_times:
        cell = data["cells"].get(t)
        if not cell:
            continue
        themes = ", ".join(cell["themes"][:3]) or "n/a"
        sections.append(f"""\
<div class="detail-section">
  <strong>{t}</strong> | score={cell['score']:.1f} | {cell['change_str']} | AI: {cell['ai']}
  <br>Themes: {themes}
  <br>Reason: {_escape(cell['reason'][:120])}
</div>""")
    return f"""\
<tr class="detail-row">
  <td colspan="{len(run_times) + 2}">
    <div class="detail-content">
      <div><strong>{_escape(ticker)} — {_escape(data['company_name'])}</strong></div>
      {"".join(sections)}
    </div>
  </td>
</tr>"""


def _render_html(runs: list[dict], date_str: str) -> str:
    if not runs:
        return _HTML_TEMPLATE.format(
            body=f'<p class="empty">No runs yet for {date_str}.</p>',
            disclaimer=DISCLAIMER,
            date_str=date_str,
        )

    run_times, ticker_map = _build_pivot(runs)
    tickers = sorted(ticker_map.keys())

    # Header
    header_cols = "".join(f'<th class="run-col">{t}</th>' for t in run_times)
    thead = f"""\
<thead>
  <tr>
    <th class="ticker-col">Ticker</th>
    <th class="company-col">Company</th>
    {header_cols}
  </tr>
</thead>"""

    # Body rows
    rows_html = []
    for ticker in tickers:
        data = ticker_map[ticker]
        cells = "".join(_render_cell(data["cells"].get(t)) for t in run_times)
        rows_html.append(f"""\
<tr class="signal-row" onclick="toggleDetail(this)">
  <td class="ticker">{_escape(ticker)}</td>
  <td class="company">{_escape(data['company_name'])}</td>
  {cells}
</tr>
{_render_detail_row(ticker, data, run_times)}""")

    body = f"""\
<div class="table-scroll">
  <table>
    {thead}
    <tbody>
      {"".join(rows_html)}
    </tbody>
  </table>
</div>"""

    return _HTML_TEMPLATE.format(body=body, disclaimer=DISCLAIMER, date_str=date_str)


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SignalWatch - Watchlist {date_str}</title>
<style>
:root {{
  --bg: #0d1117;
  --card: #161b22;
  --border: #30363d;
  --text: #c9d1d9;
  --muted: #8b949e;
  --accent: #58a6ff;
  --green: #3fb950;
  --red: #f85149;
  --yellow: #d29922;
}}
* {{ box-sizing: border-box; margin: 0; padding: 0; }}
body {{
  background: var(--bg);
  color: var(--text);
  font-family: "Segoe UI", system-ui, -apple-system, sans-serif;
  line-height: 1.6;
  padding: 1rem;
  max-width: 1400px;
  margin: 0 auto;
}}
h1 {{ font-size: 1.6rem; margin-bottom: .25rem; }}
.subtitle {{ color: var(--muted); font-size: .85rem; margin-bottom: 1.5rem; }}
.empty {{ color: var(--muted); padding: 2rem; text-align: center; }}
.table-scroll {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: .82rem; }}
th, td {{
  padding: .4rem .6rem;
  text-align: left;
  border-bottom: 1px solid var(--border);
  vertical-align: top;
}}
th {{
  color: var(--muted);
  font-weight: 600;
  font-size: .7rem;
  text-transform: uppercase;
  letter-spacing: .5px;
  background: #1c2333;
  position: sticky;
  top: 0;
  z-index: 1;
}}
th.ticker-col {{ min-width: 70px; }}
th.company-col {{ min-width: 140px; }}
th.run-col {{ min-width: 110px; text-align: center; }}
td.ticker {{ font-weight: 700; color: var(--accent); white-space: nowrap; }}
td.company {{ color: var(--muted); white-space: nowrap; max-width: 160px; overflow: hidden; text-overflow: ellipsis; }}
td.cell {{ text-align: center; padding: .3rem .4rem; }}
td.cell-empty {{ color: var(--muted); text-align: center; }}
.cell-score {{ font-weight: 700; font-size: .9rem; }}
.cell-price {{ font-size: .75rem; color: var(--muted); }}
.cell-change {{ font-size: .75rem; font-weight: 600; }}
.cell-ai {{ font-size: .7rem; margin-top: .1rem; }}
.change-pos {{ color: var(--green); }}
.change-neg {{ color: var(--red); }}
.ai-high {{ color: var(--green); font-weight: 600; }}
.ai-med {{ color: var(--yellow); font-weight: 600; }}
.ai-low {{ color: var(--red); font-weight: 600; }}
.ai-na {{ color: var(--muted); }}
.signal-row {{ cursor: pointer; transition: background .15s; }}
.signal-row:hover {{ background: #1c2333; }}
.detail-row {{ display: none; }}
.detail-row.open {{ display: table-row; }}
.detail-content {{
  background: #0d1117;
  padding: .75rem 1rem;
  font-size: .82rem;
  color: var(--muted);
  white-space: normal;
  border-top: 1px solid var(--border);
}}
.detail-section {{ margin-bottom: .5rem; padding-bottom: .5rem; border-bottom: 1px solid var(--border); }}
.detail-section:last-child {{ border-bottom: none; margin-bottom: 0; }}
.disclaimer {{ color: var(--muted); font-size: .75rem; text-align: center; margin-top: 2rem; }}
</style>
</head>
<body>
<h1>SignalWatch</h1>
<p class="subtitle">Watchlist for {date_str} (CST) — rows = tickers, columns = runs (newest left). Click row for details.</p>
{body}
<p class="disclaimer">{disclaimer}</p>
<script>
function toggleDetail(row) {{
  var detail = row.nextElementSibling;
  if (detail) detail.classList.toggle('open');
}}
</script>
</body>
</html>
"""
