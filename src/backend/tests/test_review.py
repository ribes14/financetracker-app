"""Clean-up of old incomes, notes/edits, undo, bank freshness and shared settings."""
import json

from ft.categories import original_description, split_note, with_note
from ft.cleanup import candidates, split_hint
from tests.test_api import ACCOUNTS, FakeNotion, answers, api, notion_only, upload  # noqa: F401 (fixture)

DATA = {
    "accounts": [{"id": f"acc-{n}", "account": n, "balance": 0.0} for n in ACCOUNTS],
    "categories": [{"id": "c1", "category": "Entertainment"}, {"id": "c2", "category": "Shopping"}],
    "transfers": [],
    "incomes": [
        {"id": "i1", "income": "BIZUM RECIBIDO", "amount": 21.3, "date": "2026-05-10T00:00:00", "account": "ImaginBank"},
        {"id": "i2", "income": "Salary", "amount": 1500.0, "date": "2026-05-30T00:00:00", "account": "ImaginBank"},
        {"id": "i3", "income": "WWW.SHOPLAND", "amount": 30.0, "date": "2026-05-12T00:00:00", "account": "Revolut"},
        {"id": "i4", "income": "Birthday gift", "amount": 40.0, "date": "2026-05-12T00:00:00", "account": "Revolut"}],
    "expenses": [
        {"id": "e1", "expense": "Trattoria Roma", "amount": 42.6, "date": "2026-05-09T00:00:00", "account": "Revolut", "category": "Entertainment"},
        {"id": "e2", "expense": "Shopland", "amount": 30.0, "date": "2026-05-02T00:00:00", "account": "Revolut", "category": "Shopping"},
        {"id": "e3", "expense": "BIZUM ENVIADO", "amount": 12.0, "date": "2026-05-03T00:00:00", "account": "ImaginBank", "category": "Entertainment"}],
}


def client(api, data=DATA):  # noqa: F811
    api.save_data(json.loads(json.dumps(data)))
    return api.app.test_client()


def test_candidates_skip_real_income_and_suggest():
    found = {c["id"]: c for c in candidates(DATA, set())}
    assert set(found) == {"i1", "i3"}
    assert found["i1"]["category"] == "Entertainment" and "half of Trattoria Roma" in found["i1"]["hint"]
    assert found["i3"]["shop"] and found["i3"]["category"] == "Shopping"
    assert {c["id"] for c in candidates(DATA, {"i1"})} == {"i3"}


def test_split_hint_does_not_trust_round_thirds():
    past = [{"expense": "Some Bar", "amount": 60.0, "date": "2026-05-01", "category": "x"}]
    assert split_hint(20.0, "2026-05-02", past) is None
    assert split_hint(30.0, "2026-05-02", past)["parts"] == 2
    assert split_hint(30.0, "2026-04-30", past) is None and split_hint(30.0, "2026-06-30", past) is None


def test_refund_replaces_income_and_can_be_undone(api):  # noqa: F811
    c = client(api)
    assert c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund"}).status_code == 400
    assert api.notion.created == []
    r = c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Entertainment"})
    assert r.status_code == 200, r.json
    db, props = api.notion.created[0]
    assert db == "EXPENSES" and props["Amount"]["number"] == -21.3 and api.notion.archived == ["i1"]
    d = api.load_data()
    assert "i1" not in [i["id"] for i in d["incomes"]]
    assert d["expenses"][-1]["expense"] == "Paid back - BIZUM RECIBIDO" and d["expenses"][-1]["amount"] == -21.3
    assert c.post("/api/history/undo", json={"id": r.json["action_id"]}).status_code == 200
    d = api.load_data()
    assert sorted(i["id"] for i in d["incomes"]) == ["i1", "i2", "i3", "i4"] and len(d["expenses"]) == 3
    assert c.post("/api/history/undo", json={"id": r.json["action_id"]}).status_code == 409


@notion_only
def test_shop_refund_title_and_failed_archive_changes_nothing(api, monkeypatch):  # noqa: F811
    c = client(api)
    real = api.notion.pages.update

    def update(page_id, **kw):
        if page_id == "i3":
            raise RuntimeError("offline")
        real(page_id, **kw)
    api.notion.pages.update = update
    before = api.load_data()
    r = c.post("/api/cleanup/decide", json={"id": "i3", "decision": "refund", "category": "Shopping"})
    assert r.status_code == 502 and api.load_data() == before
    assert api.notion.archived == ["page-1"]                      # the new page was taken back
    api.notion.pages.update = real
    c.post("/api/cleanup/decide", json={"id": "i3", "decision": "refund", "category": "Shopping"})
    assert api.load_data()["expenses"][-1]["expense"] == "Refund - WWW.SHOPLAND"


def test_keep_as_income_is_remembered_until_undone(api):  # noqa: F811
    c = client(api)
    a = c.post("/api/cleanup/decide", json={"id": "i1", "decision": "income"}).json["action_id"]
    assert [i["id"] for i in c.get("/api/cleanup").json["items"]] == ["i3"]
    assert api.notion.created == api.notion.archived == []
    c.post("/api/history/undo", json={"id": a})
    assert len(c.get("/api/cleanup").json["items"]) == 2


def test_notes_keep_the_bank_text():
    t = with_note("BIZUM ENVIADO", "  dinner — with  friends ")
    assert t == "BIZUM ENVIADO — dinner - with friends" and original_description(t) == "BIZUM ENVIADO"
    assert with_note(t, "taxi") == "BIZUM ENVIADO — taxi" and with_note(t, "") == "BIZUM ENVIADO"
    assert original_description("Paid back - X — y") == "X" and split_note("Shop - A") == ("Shop - A", "")


def test_edit_and_undo_in_order(api):  # noqa: F811
    c = client(api)
    edit = lambda **k: c.post("/api/transactions/edit", json=dict(section="expenses", id="e3", **k))
    assert edit(category="Nope").status_code == 400
    first = edit(note="dinner", category="Shopping").json
    assert first["record"]["expense"] == "BIZUM ENVIADO — dinner" and first["record"]["category"] == "Shopping"
    assert edit(note="dinner").json["action_id"] is None          # nothing changed, nothing recorded
    second = edit(note="taxi").json
    r = c.post("/api/history/undo", json={"id": first["action_id"]})
    assert r.status_code == 409 and "Undo that first" in r.json["message"]
    for a in (second, first):
        assert c.post("/api/history/undo", json={"id": a["action_id"]}).status_code == 200
    e3 = next(e for e in api.load_data()["expenses"] if e["id"] == "e3")
    assert e3["expense"] == "BIZUM ENVIADO" and e3["category"] == "Entertainment"


def _import(api, c):  # noqa: F811
    plan = upload(c).json
    ov = answers(plan)
    noted = next(e for e in plan["entries"] if e["kind"] == "expense" and not e.get("trade"))
    ov[noted["id"]] = {"note": "with friends"}
    r = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": ov})
    assert r.status_code == 200, r.json
    return plan, r.json


def test_undo_import_removes_every_row_and_allows_importing_again(api):  # noqa: F811
    c = api.app.test_client()
    plan, done = _import(api, c)
    titles = [e["expense"] for e in api.load_data()["expenses"]]
    assert any(t.endswith(" — with friends") for t in titles)
    notion, api.notion = api.notion, None
    assert upload(c).json["summary"]["new"] == 0                  # the note does not break duplicate detection
    api.notion = notion
    h = c.get("/api/history").json["actions"][0]
    assert h["total"] == done["pushed"] and h["files"]
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 200
    assert len(set(notion.archived)) == done["pushed"]
    d = api.load_data()
    assert not d["incomes"] and not d["expenses"] and not d["transfers"]
    api.notion = None
    assert upload(c).json["summary"]["new"] == plan["summary"]["new"]


@notion_only
def test_failed_undo_continues_where_it_stopped(api):  # noqa: F811
    c = api.app.test_client()
    _, done = _import(api, c)
    real, calls = api.notion.pages.update, []

    def flaky(page_id, **kw):
        calls.append(page_id)
        if len(calls) == 4:
            raise RuntimeError("offline")
        real(page_id, **kw)
    api.notion.pages.update = flaky
    r = c.post("/api/history/undo", json={"id": done["action_id"]})
    assert r.status_code == 502 and f"{done['pushed'] - 3} movement(s)" in r.json["message"]
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 200
    assert len(api.notion.archived) == len(set(api.notion.archived)) == done["pushed"]


def test_import_cannot_be_undone_under_a_later_change(api):  # noqa: F811
    c = api.app.test_client()
    _, done = _import(api, c)
    d = api.load_data()
    d["categories"] = DATA["categories"]
    d["accounts"] = DATA["accounts"]
    api.save_data(d)
    inc = d["incomes"][0]
    later = c.post("/api/cleanup/decide", json={"id": inc["id"], "decision": "refund", "category": "Shopping"}).json
    assert later["success"], later
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 409
    assert c.post("/api/history/undo", json={"id": later["action_id"]}).status_code == 200
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 200


def test_status_reports_bank_freshness_and_gap(api):  # noqa: F811
    c = client(api, dict({k: [] for k in DATA}, accounts=DATA["accounts"]))
    assert all(b["last"] is None for b in c.get("/api/status").json["banks"])
    api._write_json("coverage.json", {"Revolut": "2020-01-01"})
    api.notion = None
    plan = upload(c).json
    assert [g["bank"] for g in plan["gaps"]] == ["Revolut"]
    assert c.get("/api/status").json["staged"] == 3
    api.notion = FakeNotion(ACCOUNTS)
    c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": answers(plan)})
    banks = {b["bank"]: b["last"] for b in c.get("/api/status").json["banks"]}
    assert all(banks[f["bank"]] >= f["to"] for f in plan["files"])


def test_settings_are_validated_and_shared(api):  # noqa: F811
    c = api.app.test_client()
    assert c.get("/api/settings").json == {}
    c.post("/api/settings", json={"budgets": {"Shopping": "100"}, "savings_target": 30})
    assert c.get("/api/settings").json == {"budgets": {"Shopping": 100.0}, "savings_target": 30.0}
    for bad in ({"budgets": {"a": -1}}, {"budgets": [1]}, {"savings_target": 0}, {"savings_target": "x"}, {"budgets": {"a": "nan"}}):
        assert c.post("/api/settings", json=bad).status_code == 400
    assert c.get("/api/settings").json["budgets"] == {"Shopping": 100.0}


def test_portfolio(api):  # noqa: F811
    from ft.trades import make_trade
    trades = [make_trade("b", "2026-01-01", "BUY", "X1", "Acme", 4, 10, 40, 1, 0),
              make_trade("s", "2026-02-01", "SELL", "X1", "Acme", 1, 15, 15, 1, 0)]
    api.store.save_analysis({t["id"]: t for t in trades}, {})
    p = api.app.test_client().get("/api/portfolio").json
    assert p["cost"] == 30 and p["realized"] == 5 and p["positions"][0]["average"] == 10


def test_statements_with_nothing_new_do_not_stay_waiting(api):  # noqa: F811
    c = api.app.test_client()
    _import(api, c)
    api.notion = None                                             # the fake Notion would come back empty
    assert upload(c).json["summary"]["new"] == 0
    assert c.get("/api/status").json["staged"] == 0
