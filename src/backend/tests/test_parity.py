"""The same requests on both storages must get the same answers. What differs on purpose is listed here. Synthetic data only."""
import json
import re

from tests.test_api import answers, api, upload  # noqa: F401 (fixture)
from tests.test_review import client
from tests.test_sqlite import say_account
from tests.test_trades import BUYS, commit, preview, row

ANSWERS = {}


def session(api):  # noqa: F811
    """A whole visit: every answer, in order."""
    c, out = client(api), []
    say = lambda name, r: out.append((name, r.status_code, r.json))
    if api.store.can_sync:
        api.sync_data = lambda: None                 # the fake Notion would come back empty
    p = upload(c).json
    out.append(("preview", 200, p))
    ov = {**answers(p), **{e["id"]: {"from": "Revolut", "to": "MyInvestor"} for e in p["entries"] if e["kind"] == "transfer" and (e["needs_input"] or "?" in (e["from"], e["to"]))}}
    body = {"overrides": ov}
    moved = next(e["id"] for e in p["entries"] if e["kind"] == "transfer" and e["status"] == "new" and not e.get("trade"))
    say("problems", commit(c, p, overrides={**ov, moved: {"from": "Revolut", "to": "Revolut"}}))
    say("dry import", commit(c, p, **body, dry_run=True))
    say("import", commit(c, p, **body))
    out.append(("again", 200, upload(c).json))
    say("sale", commit(c, say_account(c, preview(c, BUYS + row("10-01", "SELL", 5, 70, fee="-1.00")))))
    for dry in (True, False):
        say("refund", c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping", "dry_run": dry}))
        say("keep", c.post("/api/cleanup/decide", json={"id": "i3", "decision": "income", "dry_run": dry}))
        say("edit", c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x", "category": "Shopping", "dry_run": dry}))
        say("bad edit", c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "category": "Nope", "dry_run": dry}))
    c.post("/api/settings", json={"budgets": {"Shopping": 10, "Nope": 1.5}, "savings_target": 30})
    for url in ("cleanup", "status", "settings", "portfolio", "suggest-categories", "predictions", "history", "data"):
        say(url, c.get(f"/api/{url}"))
    for a in [a["id"] for a in c.get("/api/history").json["actions"]]:
        say("dry undo", c.post("/api/history/undo", json={"id": a, "dry_run": True}))
        say("undo", c.post("/api/history/undo", json={"id": a}))
    say("history", c.get("/api/history"))
    return out


def comparable(name, answer):
    """Without ids and moments, and without what the database improves."""
    a = json.loads(json.dumps(answer))
    a.pop("batch_id", None)
    if name in ("problems", "import", "sale"):
        a.pop("message")                             # one pushes to Notion, the other saves here
    if name in ("preview", "again"):
        for r in a["reconcile"]:                     # balances are always up to date
            [r.pop(k) for k in ("dashboard_now", "projected", "diff")]
        a.pop("refreshed")
        a["learn_ibans"].pop("ES0000000000000000000000", None)       # the one of the account of the file: only the database learns it
        a.pop("unassigned", None)                    # only the database can have two accounts of a bank
        assert a.pop("unknown", []) == []            # only the database can be taught another bank
        a["summary"].pop("needs_input")              # only Notion has to be answered
        for k in ("openings", "own", "who", "joined", "pots"):         # only the database works out balances and asks whose a transfer is
            a.pop(k, None)
        for e in a["entries"]:
            e.pop("why", None)                       # only the database says it
            if e["ask"] or e["conf"] in ("needs_input", "open"):
                [e.pop(k) for k in ("conf", "needs_input", "notes")]
                e.update({k: None for k in ("from", "to") if e[k] == "?"})
        a["files"] = [{k: v for k, v in f.items() if k not in ("account", "format", "how", "iban", "options")} for f in a["files"]]
    if name == "data":
        a = {s: [{k: v for k, v in r.items() if k not in ("grossAmount", "withholdingTax", "netAmount")} for r in a[s]] for s in ("incomes", "expenses", "transfers")}
    text = re.sub(r'"(action_id|at|id)": "[^"]*"', r'"\1": "?"', json.dumps(a, sort_keys=True, ensure_ascii=False))
    return json.loads(text)


def test_same_answers(api):  # noqa: F811
    mine = [(name, code, comparable(name, a)) for name, code, a in session(api)]
    ANSWERS[type(api.store).__name__] = mine
    if len(ANSWERS) < 2:
        return                                       # the second storage compares
    a, b = ANSWERS.values()
    assert [x[:2] for x in a] == [x[:2] for x in b]
    for x, y in zip(a, b):
        assert x == y, x[0]
