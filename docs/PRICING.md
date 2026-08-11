# Market Data Pricing Logic

## Problem

Finnhub quote endpoint returns multiple prices. Using the wrong one gives stale or misleading data.

## Finnhub Quote Fields

| Field | Meaning |
|-------|---------|
| `c` | Current price |
| `d` | Change amount |
| `dp` | Change % |
| `h` | Day high |
| `l` | Day low |
| `o` | Open price |
| `pc` | Previous close |
| `t` | Timestamp |

## Smart Selection

```
if current == previous_close (within 1 cent):
    use open price    # market not open yet, current is stale
else:
    use current price # market is trading
```

## Examples

| Time | Market | `c` | `pc` | `o` | Used | Why |
|------|--------|-----|------|-----|------|-----|
| 7:00 AM | Closed | 192.98 | 192.98 | 183.44 | **183.44** | `c == pc`, stale |
| 8:40 AM | Open | 186.77 | 192.98 | 183.44 | **186.77** | `c != pc`, live |
| 10:40 AM | Open | 185.50 | 192.98 | 183.44 | **185.50** | `c != pc`, live |

## Schedule

- 8:40, 10:40, 12:40, 14:40 CST
- First scan 10 min after market open (8:30)
- Accuracy review at 16:00 CST
