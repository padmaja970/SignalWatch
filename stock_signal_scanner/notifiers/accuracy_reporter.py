"""Generate accuracy review HTML report from the database.

Idempotent — reads accuracy_reviews table and rebuilds the page each call.
"""

from __future__ import annotations

import html
import sqlite3
from datetime import datetime
from pathlib import Path

from stock_signal_scanner.config import CST, PROJECT_ROOT, Settings

DISCLAIMER = "For research/watchlist purposes only. Not financial advice."


def generate_accuracy_report(settings: Settings, date_str: str | None = None) -> str:
    """Generate accuracy HTML report for a given date."""
    if date_str is None:
        date_str = datetime.now(CST).strftime("%Y-%m-%d")

    db_path = Path(settings.database_path)
    if not db_path.exists():
        return ""

    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    rows = conn.execute(
        """
        SELECT run_id, ticker, signal_time, ai_confidence, predicted_direction,
               signal_change_pct, actual_close_price, actual_change_pct, is_accurate, reason
        FROM accuracy_reviews WHERE date_str = ?
        ORDER BY signal_time DESC, ticker
        """,
        (date_str,),
    ).fetchall()
    conn.close()

    reviews = [dict(row) for row in rows]
    html_content = _render_html(reviews, date_str)

    logs_dir = PROJECT_ROOT / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    out_path = logs_dir / f"accuracy_{date_str}.html"
    out_path.write_text(html_content, encoding="utf-8")
    return str(out_path.resolve())


def _escape(text) -> str:
    return html.escape(str(text), quote=True)


def _direction_badge(direction: str) -> str:
    cls = "dir-up" if direction == "up" else "dir-down" if direction == "down" else "dir-neutral"
    return f'<span class="badge {cls}">{direction.upper()}</span>'


def _accuracy_badge(is_accurate: int) -> str:
    cls = "acc-yes" if is_accurate else "acc-no"
    label = "YES" if is_accurate else "NO"
    return f'<span class="badge {cls}">{label}</span>'


def _render_row(review: dict, idx: int) -> str:
    sig_change = f"{review['signal_change_pct']:+.1f}%" if review['signal_change_pct'] is not None else "n/a"
    actual_change = f"{review['actual_change_pct']:+.1f}%" if review['actual_change_pct'] is not None else "n/a"
    price = f"${review['actual_close_price']:,.2f}" if review['actual_close_price'] else "n/a"

    return f"""\
      <tr>
        <td>{idx}</td>
        <td class="ticker">{_escape(review['ticker'])}</td>
        <td>{_escape(review['signal_time'][:16] if review['signal_time'] else '')}</td>
        <td>{_escape(review['ai_confidence'])}</td>
        <td>{_direction_badge(review['predicted_direction'])} {sig_change}</td>
        <td>{price} {actual_change}</td>
        <td>{_accuracy_badge(review['is_accurate'])}</td>
        <td class="reason">{_escape(review['reason'])}</td>
      </tr>
"""


def _render_html(reviews: list[dict], date_str: str) -> str:
    if not reviews:
        body = f'<p class="empty">No accuracy reviews yet for {date_str}.</p>'
    else:
        total = len(reviews)
        accurate = sum(1 for r in reviews if r["is_accurate"])
        pct = (accurate / total * 100) if total else 0

        summary = f"""\
<div class="summary">
  <div class="stat">
    <span class="stat-value">{total}</span>
    <span class="stat-label">Signals Reviewed</span>
  </div>
  <div class="stat">
    <span class="stat-value">{accurate}</span>
    <span class="stat-label">Accurate</span>
  </div>
  <div class="stat">
    <span class="stat-value">{pct:.0f}%</span>
    <span class="stat-label">Accuracy Rate</span>
  </div>
</div>
"""
        rows = "\n".join(_render_row(r, i) for i, r in enumerate(reviews, 1))
        table = f"""\
<div class="table-scroll">
  <table>
    <thead>
      <tr>
        <th>#</th>
        <th>Ticker</th>
        <th>Signal Time</th>
        <th>AI Confidence</th>
        <th>Predicted</th>
        <th>Actual Close</th>
        <th>Accurate?</th>
        <th>Reason</th>
      </tr>
    </thead>
    <tbody>
{rows}
    </tbody>
  </table>
</div>
"""
        body = summary + table

    return _HTML_TEMPLATE.format(body=body, disclaimer=DISCLAIMER, date_str=date_str)


_HTML_TEMPLATE = """\
<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>SignalWatch - Accuracy Review {date_str}</title>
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
  max-width: 1200px;
  margin: 0 auto;
}}
h1 {{ font-size: 1.6rem; margin-bottom: .25rem; }}
.subtitle {{ color: var(--muted); font-size: .85rem; margin-bottom: 1.5rem; }}
.empty {{ color: var(--muted); padding: 2rem; text-align: center; }}
.summary {{
  display: flex;
  gap: 1rem;
  margin-bottom: 1.5rem;
  flex-wrap: wrap;
}}
.stat {{
  background: var(--card);
  border: 1px solid var(--border);
  border-radius: 8px;
  padding: 1rem 1.5rem;
  text-align: center;
  min-width: 120px;
}}
.stat-value {{ font-size: 1.8rem; font-weight: 700; color: var(--accent); }}
.stat-label {{ font-size: .75rem; color: var(--muted); text-transform: uppercase; }}
.table-scroll {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: .85rem; }}
th, td {{
  padding: .5rem .75rem;
  text-align: left;
  border-bottom: 1px solid var(--border);
  white-space: nowrap;
}}
th {{
  color: var(--muted);
  font-weight: 600;
  font-size: .72rem;
  text-transform: uppercase;
  letter-spacing: .5px;
}}
td.ticker {{ font-weight: 700; color: var(--accent); }}
td.reason {{ white-space: normal; max-width: 400px; font-size: .8rem; }}
.badge {{
  display: inline-block;
  padding: .15rem .4rem;
  border-radius: 4px;
  font-size: .72rem;
  font-weight: 600;
  text-transform: uppercase;
}}
.dir-up {{ background: rgba(63,185,80,.15); color: var(--green); }}
.dir-down {{ background: rgba(248,81,73,.15); color: var(--red); }}
.dir-neutral {{ background: rgba(139,148,158,.15); color: var(--muted); }}
.acc-yes {{ background: rgba(63,185,80,.15); color: var(--green); }}
.acc-no {{ background: rgba(248,81,73,.15); color: var(--red); }}
.disclaimer {{ color: var(--muted); font-size: .75rem; text-align: center; margin-top: 2rem; }}
</style>
</head>
<body>
<h1>Accuracy Review</h1>
<p class="subtitle">Post-market analysis for {date_str} — predicted vs actual direction.</p>
{body}
<p class="disclaimer">{disclaimer}</p>
</body>
</html>
"""
