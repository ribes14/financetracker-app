"""Refunds, people paying you back and learned categories. Synthetic data only."""
import io
import json

import pytest

from ft.categories import Memory, merchant
from ft.planner import build_plan
from tests.test_api import api  # noqa: F401 (fixture)
from tests.test_engine import RULES, TR

HEAD = TR.splitlines()[0] + "\n"
R_HEAD = "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
I_HEAD = "Concepto;Fecha;Importe;Saldo disponible\n"
CATS = [{"category": c, "id": f"cat-{c}"} for c in ("Shopping", "Grocery", "Bills", "Leisure")]
PAST = {"categories": CATS, "expenses": [
    {"expense": "WWW.SHOP", "amount": 20.0, "date": "2026-09-01", "category": "Shopping", "account": "Trade Republic"},
    {"expense": "LIDL IRELAND", "amount": 9.0, "date": "2026-09-01", "category": "Grocery", "account": "Trade Republic"},
    {"expense": "LIDL SPAIN", "amount": 8.0, "date": "2026-09-02", "category": "Grocery", "account": "Trade Republic"}]}


def card(day, name, amount, typ="CARD_TRANSACTION"):
    vals = [f"2026-{day}T10:00:00Z", f"2026-{day}", "DEFAULT", "CASH", typ, "", name, "", "", "", amount, "", "", "EUR",
            "", "", "", name, f"id-{day}-{name}-{amount}", "", "", "", ""]
    return ",".join(f'"{v}"' for v in vals) + "\n"


def tr(*rows, existing=None, rules=RULES):
    return build_plan([("t.csv", (HEAD + "".join(rows)).encode())], rules, existing or {})["entries"]


def imagin(row, existing=None):
    return build_plan([("i.csv", (I_HEAD + row).encode())], RULES, existing or {})["entries"]


def revolut(row, existing=None, rules=RULES):
    return build_plan([("r.csv", (R_HEAD + row).encode())], rules, existing or {})["entries"]


PAT = "Transfer,Current,2026-10-01 10:00:00,2026-10-01 10:00:00,Transfer from PAT PARTNER,12.50,0,EUR,COMPLETED,50\n"


def test_card_refund_goes_back_to_the_category_of_the_purchase():
    (e,) = tr(card("09-05", "WWW.SHOP", "20.00"), existing=PAST)
    assert (e["kind"], e["category"], e["needs_input"]) == ("refund", "Shopping", False)
    assert any("2026-09-01" in n for n in e["notes"])


def test_revolut_refund():
    (e,) = revolut("Card Refund,Current,2026-10-01 10:00:00,2026-10-01 10:00:00,Shop,5,0,EUR,COMPLETED,50\n", PAST)
    assert (e["kind"], e["category"]) == ("refund", "Shopping")


def test_shop_called_pinterest_is_an_expense():
    (e,) = tr(card("09-05", "PINTEREST ADS", "-20.00"))
    assert (e["kind"], e["amount"]) == ("expense", 20.0)


def test_stored_refund_is_recognised_in_the_old_and_the_new_form():
    row = card("09-05", "WWW.SHOP", "20.00")
    new = {"expenses": [{"expense": "Refund - WWW.SHOP", "amount": -20.0, "date": "2026-09-05", "account": "Trade Republic"}]}
    old = {"incomes": [{"income": "WWW.SHOP", "amount": 20.0, "date": "2026-09-05", "account": "Trade Republic"}]}
    for ex in (new, old):
        assert tr(row, existing=ex)[0]["status"] == "duplicate"


def test_refund_does_not_hide_a_purchase_of_the_same_amount():
    ex = {"expenses": [{"expense": "Refund - WWW.SHOP", "amount": -20.0, "date": "2026-09-05", "account": "Trade Republic"}]}
    assert tr(card("09-05", "WWW.SHOP", "-20.00"), existing=ex)[0]["status"] == "new"


def test_received_bizum_and_person_ask_but_payroll_and_sent_bizum_do_not():
    assert imagin("BIZUM RECIBIDO;01/10/2026;10,00EUR;20,00EUR\n")[0]["needs_input"]
    assert revolut(PAT)[0]["needs_input"]
    assert not imagin("BIZUM ENVIADO;01/10/2026;-10,00EUR;20,00EUR\n")[0]["needs_input"]
    assert not imagin("NOMINA;01/10/2026;1000,00EUR;1010,00EUR\n")[0]["needs_input"]


def test_remembered_person_is_not_asked_again():
    (e,) = revolut(PAT, rules=dict(RULES, _learned_people={"pat": "refund"}))
    assert (e["kind"], e["needs_input"]) == ("refund", False)


def test_merchant_names():
    assert merchant("WWW.AMAZON*AB12CD34E") == merchant("WWW.AMAZON* ZX98YW76V") == merchant("www.amazon.com") == "amazon"
    assert merchant("Fee -  Amazon.com") == "fee" and merchant("BIZUM ENVIADO") == ""


def test_new_shop_uses_what_similar_shops_were():
    past = [{"expense": "Bar A", "category": "Leisure"}, {"expense": "Cafe B", "category": "Leisure"}]
    types = {"bar a": "5812", "cafe b": "5812"}
    assert Memory(past, None, types).suggest("Pizza C", "5812") == "Leisure"
    assert Memory(past, None, types).suggest("Pizza C", "9999") is None
    assert Memory(past[:1], None, types).suggest("Pizza C", "5812") is None          # one shop is not a pattern


def test_suggestions_use_the_shop_then_the_brand_and_stay_silent_when_unsure():
    m = Memory(PAST["expenses"] + [{"expense": "Bar", "category": "Leisure"}, {"expense": "Bar", "category": "Bills"}])
    assert m.suggest("LIDL 0136 DUBLIN") == "Grocery" and m.suggest("WWW.SHOP*A1") == "Shopping"
    assert m.suggest("Bar") is None and m.suggest("Never seen") is None and m.suggest("BIZUM ENVIADO") is None


# ------------------------------------------------------------------ API
@pytest.fixture
def client(api):
    data = {k: [] for k in ("incomes", "transfers", "accounts")}
    api.save_data(dict(data, **PAST))
    api.sync_data = lambda: None                 # keep PAST instead of the empty fake Notion
    return api, api.app.test_client()


def preview(c, text):
    return c.post("/api/import/preview", data={"files": [(io.BytesIO(text.encode()), "x.csv")]}, content_type="multipart/form-data").json


def commit(c, p, overrides=None):
    return c.post("/api/import/commit", json={"batch_id": p["batch_id"], "overrides": overrides or {}})


def test_refund_is_pushed_as_negative_expense_with_category(client):
    api, c = client
    assert commit(c, preview(c, HEAD + card("09-05", "WWW.SHOP", "20.00"))).status_code == 200
    (db, props), = api.notion.created
    assert db == "EXPENSES" and props["Amount"]["number"] == -20.0
    assert props["Category"]["relation"] == [{"id": "cat-Shopping"}]
    assert props["Expense"]["title"][0]["text"]["content"] == "Refund - WWW.SHOP"
    assert preview(c, HEAD + card("09-05", "WWW.SHOP", "20.00"))["summary"]["new"] == 0


def test_payback_needs_an_answer_and_a_category_and_can_be_remembered(client, tmp_path):
    api, c = client
    p = preview(c, R_HEAD + PAT)
    eid = p["entries"][0]["id"]
    if not api.store.can_manage:                    # the database takes it as income until you say something else
        assert commit(c, p).status_code == 400
        assert commit(c, p, {eid: {"kind": "refund"}}).status_code == 400
    assert api.notion.created == []
    assert commit(c, p, {eid: {"kind": "refund", "category": "Leisure", "remember": True}}).status_code == 200
    assert api.notion.created[0][1]["Amount"]["number"] == -12.5
    assert api.store.rules()["_learned_people"] == {"patpartner": "refund"}


def test_answer_income_stays_income(client):
    api, c = client
    p = preview(c, R_HEAD + PAT)
    assert commit(c, p, {p["entries"][0]["id"]: {"kind": "income"}}).status_code == 200
    assert api.notion.created[0][0] == "INCOMES"


def test_suggested_category_is_pushed_and_can_be_changed_or_cleared(client):
    api, c = client
    for ov, want in ((None, "cat-Grocery"), ({"category": "Bills"}, "cat-Bills"), ({"category": ""}, None)):
        api.notion.created.clear()
        api.save_data(dict({k: [] for k in ("incomes", "transfers", "accounts")}, **PAST))
        p = preview(c, HEAD + card("10-05", "LIDL IRELAND", "-3.00"))
        assert commit(c, p, {p["entries"][0]["id"]: ov} if ov else None).status_code == 200
        assert (api.notion.created[0][1].get("Category") or {"relation": [{"id": None}]})["relation"][0]["id"] == want


def test_suggest_endpoint(client):
    api, c = client
    d = api.load_data()
    d["expenses"].append({"id": "x1", "expense": "WWW.SHOP*A1", "amount": 1.0, "date": "2026-10-01", "category": "Uncategorized"})
    api.save_data(d)
    assert c.get("/api/suggest-categories").json == {"x1": "Shopping"}
