"""What somebody does with the app, and every answer. The same visit was done with the version before accounts had a type on a
database that `migrate_notion.py` had made from a Notion with a life: `from_notion.sql` is that database and `answers.json` what
it answered. To make them again: copy this file and `make.py` to that version, and run `pytest tests/upgrade/make.py`."""
import io
import json
import re

from tests.test_engine import IMAGIN, REVOLUT, TR
from tests.test_sqlite import I_HEAD, R_HEAD, TR_HEAD, card, revolut
from tests.test_trades import HEAD, row

URLS = ("data", "status", "history", "settings", "portfolio", "cleanup", "suggest-categories", "predictions", "audit")
LATER = (R_HEAD + revolut("11-02", "Shopland", "-20", "1063.66") + revolut("11-03", "Top-Up by *1111", "40", "1103.66", kind="Topup")
         + revolut("11-04", "To Jane Doe", "-88.40", "1015.26", kind="Transfer") + revolut("11-05", "Shopland", "20", "1035.26"),
         I_HEAD + "SHOP;05/11/2026;-3,50EUR;56,50EUR\nRevolut**9999*;03/11/2026;-40,00EUR;60,00EUR\n",
         TR_HEAD + card("11-04", "", "88.40", "n1", type="TRANSFER_INBOUND", who="Jane Doe", iban="ES1100000000000000000001", text="Incoming") + card("11-05", "Cafe", "-2.10", "n2"))
SALE = (HEAD + row("11-10", "BUY", 1, 65) + row("11-12", "SELL", 5, 80, fee="-1.00", tax="-3.00"),)


def visit(c):
    """[(what, code, answer)]"""
    out = []

    def say(name, r):
        assert r.status_code < 500, (name, r.json)
        out.append([name, r.status_code, plain(r.json)])
        return r.json

    def send(name, files):
        return say(name, c.post("/api/import/preview", data={"files": [(io.BytesIO(t.encode()), f"{i}.csv") for i, t in enumerate(files)]}, content_type="multipart/form-data"))
    look = lambda when: [say(f"{u}, {when}", c.get(f"/api/{u}")) for u in URLS]
    look("at the beginning")
    send("the same statements", (REVOLUT, IMAGIN, TR))
    c.post("/api/import/clear")
    done = []
    for name, files in (("new statements", LATER), ("a sale", SALE)):
        p = send(name, files)
        ov = {e["id"]: {"kind": "income"} for e in p["entries"] if e.get("ask") and e["needs_input"]}
        ov.update({e["id"]: {"category": "Shopping"} for e in p["entries"] if e["kind"] == "refund"})
        for dry in (True, False):
            r = say(f"{name}, imported{' (simulation)' * dry}", c.post("/api/import/commit", json={"batch_id": p["batch_id"], "overrides": ov, "dry_run": dry}))
        done.append(r["action_id"])
        send(f"{name}, again", files)
        c.post("/api/import/clear")
    look("with them")
    for action in reversed([a["id"] for a in reversed(c.get("/api/history").json["actions"]) if not a["undone"]]):
        say("undo", c.post("/api/history/undo", json={"id": action}))
    look("at the end")
    return out


def plain(answer):
    """Without what is different each time or each day."""
    a = json.loads(json.dumps(answer), parse_float=lambda n: round(float(n), 6))        # each Python adds up its floats in its own way
    for b in a.get("banks", []):
        b.pop("days")
    for x in a.get("categories", []):
        if isinstance(x, dict):
            x.pop("expenseThisMonth"), x.pop("usage")
    a.pop("batch_id", None)
    a.get("gaps", []).sort(key=lambda g: g["bank"])             # they came in any order
    return json.loads(re.sub(r'"(id|action_id|at|entry_id|transfer_id|group|keep)": "[^"]*"', r'"\1": "?"', json.dumps(a, ensure_ascii=False)))
