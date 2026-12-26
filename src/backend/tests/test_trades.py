"""Sales: FIFO cost, linked gain/loss, missing history, all-or-nothing push. Synthetic data only."""
import io

import pytest

from ft.planner import build_plan
from ft.trades import compute
from tests.test_api import api  # noqa: F401 (fixture)
from tests.test_engine import IMAGIN, RULES, TR, _existing_from

HEAD = TR.splitlines()[0] + "\n"
WALLET, CASH = "Trade Republic - Wallet", "Trade Republic"


def row(day, side, shares, price, fee="", tax="", asset="ACME", isin="XX1", tid=None):
    amount = shares * price * (-1 if side == "BUY" else 1)
    sh = shares if side == "BUY" else -shares
    vals = [f"2026-{day}T10:00:00.000Z", f"2026-{day}", "DEFAULT", "TRADING", side, "STOCK", asset, isin, sh, price,
            f"{amount:.2f}", fee, tax, "EUR", "", "", "", "trade", tid or f"{side}-{isin}-{day}", "", "", "", ""]
    return ",".join(f'"{v}"' for v in vals) + "\n"


BUYS = row("09-01", "BUY", 4, 50) + row("09-02", "BUY", 6, 60)      # 200 + 360 = 560


def plan(body, existing=None, ledger=None):
    return build_plan([("t.csv", (HEAD + body).encode())], RULES, existing or {}, ledger)


def result(p):
    return [e for e in p["entries"] if (e.get("trade") or {}).get("role") == "result"]


def sale(p):
    return next(e for e in p["entries"] if (e.get("trade") or {}).get("role") == "sale")


def test_full_sale_with_profit():
    p = plan(BUYS + row("10-01", "SELL", 10, 70))
    s, (g,) = sale(p), result(p)
    assert (s["kind"], s["from"], s["to"], s["amount"]) == ("transfer", WALLET, CASH, 700.0)
    assert (g["kind"], g["account"], g["amount"], g["description"]) == ("income", WALLET, 140.0, "Realized gain - ACME")
    assert g["group"] == s["group"]


def test_partial_sale_uses_oldest_shares_first_and_wallet_keeps_remaining_cost():
    ex = {"accounts": [{"account": WALLET, "balance": 0.0}]}
    p = plan(BUYS + row("10-01", "SELL", 5, 70), ex)
    assert sale(p)["trade"]["cost"] == 260.0 and result(p)[0]["amount"] == 90.0       # 4x50 + 1x60
    rec = next(r for r in p["reconcile"] if r["account"] == WALLET)
    assert (rec["bank_balance"], rec["projected"], rec["diff"]) == (300.0, 300.0, 0.0)  # 5 shares at 60


def test_loss_is_an_expense_and_wallet_still_balances():
    p = plan(BUYS + row("10-01", "SELL", 5, 40), {"accounts": [{"account": WALLET, "balance": 0.0}]})
    g = result(p)[0]
    assert (g["kind"], g["amount"], g["category"]) == ("expense", 60.0, "Investment")
    assert next(r for r in p["reconcile"] if r["account"] == WALLET)["diff"] == 0.0


def test_break_even_has_no_result_entry():
    assert result(plan(row("09-01", "BUY", 2, 50) + row("10-01", "SELL", 2, 50))) == []


def test_fee_and_withheld_tax_are_separate_and_not_in_the_gain():
    p = plan(BUYS + row("10-01", "SELL", 10, 70, fee="-1.00", tax="-5.00"))
    assert result(p)[0]["amount"] == 140.0
    d = {e["description"]: e["amount"] for e in p["entries"] if e["kind"] == "expense"}
    assert d == {"Fee - ACME": 1.0, "Tax - ACME": 5.0}


def test_two_sales_consume_lots_in_order_and_assets_do_not_mix():
    p = plan(BUYS + row("09-01", "BUY", 5, 10, asset="OTHER", isin="XX2")
             + row("10-01", "SELL", 4, 70) + row("10-02", "SELL", 6, 70))
    assert sorted(g["amount"] for g in result(p)) == [60.0, 80.0]


def test_rounding_never_leaves_cents_behind():
    trades = plan(row("09-01", "BUY", 3, 33.33) + "".join(row(f"10-0{i}", "SELL", 1, 40) for i in (1, 2, 3)))["trades"]
    _, pos = compute(trades)
    assert pos["XX1"]["cost"] == 0.0


def test_missing_purchases_ask_instead_of_inventing_a_profit():
    p = plan(row("10-01", "SELL", 5, 70))
    assert sale(p)["needs_input"] and sale(p)["trade"]["gain"] is None and result(p) == []
    p = plan(row("09-01", "BUY", 2, 50) + row("10-01", "SELL", 5, 70))      # only part of the history
    assert sale(p)["trade"]["cost"] is None and sale(p)["trade"]["missing_shares"] == 3


def test_ledger_supplies_older_purchases():
    p = plan(row("10-01", "SELL", 5, 70), ledger=plan(BUYS)["trades"])
    assert result(p)[0]["amount"] == 90.0


def test_reimport_is_all_duplicates_and_old_sale_without_profit_gets_only_the_profit():
    body = BUYS + row("10-01", "SELL", 5, 70)
    ex = _existing_from(plan(body))
    assert plan(body, ex)["summary"]["new"] == 0
    ex["incomes"] = []                                    # how sales used to be stored
    new = [e for e in plan(body, ex)["entries"] if e["status"] == "new"]
    assert [e["description"] for e in new] == ["Realized gain - ACME"]


def test_imagin_saved_with_commas():
    text = ('IBAN,Saldo disponible,Periodo,\n-,"100,00",01/09/2026 - 07/11/2026,\nConcepto,Fecha,Importe,Saldo disponible\n'
            'Revolut**9999*,03/09/2026,"-861,00EUR","100,00EUR"\nBIZUM ENVIADO,02/09/2026,"-64,00EUR","961,00EUR"\n'
            'TRANSFER. EN DIV.,02/09/2026,"62,82EUR","1.025,00EUR"\n')
    key = lambda t: [(e["kind"], e["date"], e["amount"], e["description"]) for e in
                     build_plan([("i.csv", t.encode())], RULES, {})["entries"]]
    assert key(text) == key(IMAGIN) and len(key(text)) == 3


# ------------------------------------------------------------------ API
def preview(c, body):
    return c.post("/api/import/preview", data={"files": [(io.BytesIO((HEAD + body).encode()), "t.csv")]},
                  content_type="multipart/form-data").json


def commit(c, p, **kw):
    return c.post("/api/import/commit", json=dict(batch_id=p["batch_id"], **kw))


def test_commit_pushes_sale_and_profit(api):
    c = api.app.test_client()
    r = commit(c, preview(c, BUYS + row("10-01", "SELL", 5, 70)))
    assert r.status_code == 200 and [db for db, _ in api.notion.created].count("INCOMES") == 1
    assert len(api.store.trades()) == 3


def test_failed_profit_undoes_the_sale(api):
    c = api.app.test_client()
    api.notion.fail_on = "Realized gain"
    r = commit(c, preview(c, BUYS + row("10-01", "SELL", 5, 70)))
    # Notion takes the sale back and saves the purchases; the database saves nothing at all
    whole = api.store.keeps_lines
    assert r.status_code == 207 and len(r.json["failed"]) == (4 if whole else 2) and len(api.notion.archived) == (0 if whole else 1)
    assert "boom" in next(f["error"] for f in r.json["failed"] if f["description"] == "Realized gain - ACME")
    data = api.load_data()
    assert not [t for t in data["transfers"] if t["from"] == WALLET] and not data["incomes"]


@pytest.mark.parametrize("role", ["sale", "result"])
def test_skipping_one_half_skips_both(api, role):
    c = api.app.test_client()
    p = preview(c, BUYS + row("10-01", "SELL", 5, 70))
    r = commit(c, p, skip=[e["id"] for e in p["entries"] if (e.get("trade") or {}).get("role") == role])
    assert r.json["pushed"] == 2                          # just the purchases


@pytest.mark.parametrize("bad", [None, "", "abc", -1, "nan", "inf"])
def test_unknown_cost_blocks_commit(api, bad):
    c = api.app.test_client()
    p = preview(c, row("10-01", "SELL", 5, 70))
    r = commit(c, p, overrides={sale(p)["id"]: {"cost": bad}})
    assert r.status_code == 400 and api.notion.created == []


def test_typed_cost_is_used_and_remembered(api):
    c = api.app.test_client()
    body = row("10-01", "SELL", 5, 70)
    p = preview(c, body)
    r = commit(c, p, overrides={sale(p)["id"]: {"cost": "300"}})
    assert r.status_code == 200 and r.json["pushed"] == 2
    assert next(pr for db, pr in api.notion.created if db == "INCOMES")["Amount"]["number"] == 50.0
    api.notion = None                                     # use the cached data
    assert preview(c, body)["summary"]["new"] == 0
