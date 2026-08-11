"""Debug CRM - all historical signals."""
import sqlite3
conn = sqlite3.connect("stock_signal_scanner.db")
conn.row_factory = sqlite3.Row

rows = conn.execute("""
    SELECT run_id, ticker, price, daily_change_pct, created_at
    FROM signals
    WHERE ticker = 'CRM'
    ORDER BY created_at DESC
    LIMIT 20
""").fetchall()

print("CRM signals (last 20):")
for row in rows:
    print(f"  {row['run_id']} | price={row['price']} | change={row['daily_change_pct']}% | {row['created_at']}")

conn.close()
