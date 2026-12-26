"""Investment ledger: what was bought, what it cost, and the profit or loss of every sale (FIFO).

The bank only says "you received 240 EUR for selling X". To know how much of that is profit we need the
purchases, so every trade ever seen in a statement is kept (keyed by the broker's transaction id, so uploading
the same statement twice changes nothing).

A sale becomes two linked entries that are always imported together:
  * transfer Wallet -> cash for the full proceeds (exactly what reaches the bank account), and
  * the realized gain (income) or loss (expense) booked on the Wallet.
The Wallet therefore always shows the cost of what you still own. Fees are separate expenses and are NOT part
of the gain, otherwise they would be counted twice.
"""
import hashlib
import json
import os
from collections import defaultdict, deque

GAIN_PREFIX, LOSS_PREFIX = "Realized gain - ", "Realized loss - "
LOSS_CATEGORY = "Investment"
EPS = 1e-6


def _path(data_dir):
    return os.path.join(data_dir, "trades.json")


def load_trades(data_dir: str) -> dict:
    try:
        with open(_path(data_dir), encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:        # a corrupt ledger must be noticed, not silently replaced
        return {}


def save_trades(data_dir: str, trades: dict) -> None:
    tmp = _path(data_dir) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(trades, f, indent=1, ensure_ascii=False)
    os.replace(tmp, _path(data_dir))


def merge_trades(old: dict, new: dict) -> dict:
    """New statement data wins, but a purchase cost typed in by the user is kept."""
    out = dict(old)
    for tid, t in new.items():
        manual = old.get(tid, {}).get("manual_cost")
        out[tid] = dict(t, manual_cost=manual) if manual is not None else t
    return out


def make_trade(txid, date, side, isin, name, shares, price, amount, fee, tax) -> dict:
    tid = txid or hashlib.sha1(f"{date}|{side}|{isin}|{shares}|{amount}".encode()).hexdigest()[:16]
    return {"id": tid, "date": date, "side": side, "asset": isin or name, "name": name,
            "shares": abs(shares), "price": price, "amount": round(abs(amount), 2), "fee": fee, "tax": tax}


def compute(trades: dict):
    """FIFO over the whole ledger -> ({sell id: result}, {asset: position}).
    `cost` / `gain` are None when more shares were sold than we have purchases for.
    Each investment account has its own shares: a trade can say which one is (`account`), and then positions go by (account, asset)."""
    lots = defaultdict(deque)
    pos = defaultdict(lambda: {"shares": 0.0, "cost": 0.0, "name": "", "account": None, "complete": True})
    results = {}
    for t in sorted(trades.values(), key=lambda t: (t["date"], t["side"] != "BUY", t["id"])):
        key = (t["account"], t["asset"]) if t.get("account") else t["asset"]
        p = pos[key]
        p["name"], p["account"] = t["name"], t.get("account")
        if t["side"] == "BUY":
            if t["shares"] <= EPS:
                p["complete"] = False
                continue
            lots[key].append([t["shares"], t["amount"] / t["shares"]])
            p["shares"] += t["shares"]
            p["cost"] = round(p["cost"] + t["amount"], 2)
            continue
        left, cost, q = t["shares"], 0.0, lots[key]
        while left > EPS and q:
            used = min(left, q[0][0])
            cost += used * q[0][1]
            left -= used
            q[0][0] -= used
            if q[0][0] <= EPS:
                q.popleft()
        cost = round(cost, 2)
        known = left <= EPS and t["shares"] > EPS
        p["shares"] = max(p["shares"] - t["shares"], 0.0)
        p["cost"] = round(p["cost"] - cost, 2)
        manual = t.get("manual_cost")
        if not known:
            p["complete"] = p["complete"] and manual is not None
            cost = manual
        results[t["id"]] = {"cost": cost, "gain": None if cost is None else round(t["amount"] - cost, 2),
                            "missing_shares": 0.0 if known else round(left, 6)}
    return results, dict(pos)


def loss_category(categories) -> str:
    """Where the losses go: the category that was called LOSS_CATEGORY, whatever its name is now."""
    return next((c["category"] for c in categories if c.get("role") == "investment_loss"), LOSS_CATEGORY)


def gain_entry(sale: dict, cost: float, wallet: str, losses: str = LOSS_CATEGORY) -> dict:
    """The profit/loss half of a sale; None when it broke even."""
    gain = round(sale["amount"] - cost, 2)
    if gain == 0:
        return None
    e = dict(sale)
    e.update({
        "id": hashlib.sha1(f"gain|{sale['id']}".encode()).hexdigest()[:12],
        "kind": "income" if gain > 0 else "expense", "amount": abs(gain),
        "description": (GAIN_PREFIX if gain > 0 else LOSS_PREFIX) + sale["trade"]["name"],
        "account": wallet, "from": None, "to": None, "from_conf": None, "to_conf": None,
        "conf": "certain", "needs_input": False, "status": "new", "notes": [],
        "category": losses if gain < 0 else None,
        "trade": dict(sale["trade"], role="result"),
    })
    return e


def attach_gains(entries, trades: dict, losses: str = LOSS_CATEGORY):
    """Annotate every sale with its cost and add the linked gain/loss entry right after it."""
    results, positions = compute(trades)
    out = []
    for e in entries:
        out.append(e)
        t = e["_legs"][0].extra.get("trade") if e["kind"] == "transfer" else None
        if not t or t["side"] != "SELL":
            continue
        r = results[t["id"]]
        e["group"] = e["id"]
        e["trade"] = {"id": t["id"], "role": "sale", "name": t["name"], "shares": t["shares"], "price": t["price"],
                      "fee": t["fee"], "proceeds": t["amount"], **r}
        if r["cost"] is not None:
            g = gain_entry(e, r["cost"], e["from"], losses)
            if g:
                out.append(g)
    return out, positions
