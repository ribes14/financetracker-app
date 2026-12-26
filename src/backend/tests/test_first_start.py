"""Somebody who has just arrived: transfers between their own banks without having said their name, one bank after another, and the
opening balance. Synthetic data only."""
import pytest

from tests.test_formats import teach
from tests.test_new_installation import new  # noqa: F401 (fixture)
from tests.test_sqlite import I_HEAD, R_HEAD, TR_HEAD, card, revolut, send

ME, PAL = "JANE DOE", "SAM SMITH"
SALARY = "NOMINA ACME;01/03/2026;1.500,00EUR;{}EUR\n"
# Imagin: it had 200. Salary, 300 to Revolut, 400 to Trade Republic, 100 to a bank that is taught. Newest first, as the bank does
IMAGIN = I_HEAD + "SUPERMERCADO;12/03/2026;-50,00EUR;850,00EUR\nTRANSF. INMEDIATA;10/03/2026;-100,00EUR;900,00EUR\nTRANSFERENCIA;06/03/2026;-400,00EUR;1.000,00EUR\n" \
                  "TRANSFERENCIA;03/03/2026;-300,00EUR;1.400,00EUR\n" + SALARY.format("1.700,00")
REVOLUT = R_HEAD + revolut("03-04", f"Transfer from {ME}", "300", "310", kind="Transfer") + revolut("03-05", "Cafe", "-10", "300") \
    + revolut("03-08", f"To {PAL}", "-20", "280", kind="Transfer")
TR = TR_HEAD + card("03-07", "Incoming transfer from Jane Doe", "400.00", "t1", type="TRANSFER_INSTANT_INBOUND", who="Jane Doe", iban="ES0000000000000000000001") \
    + card("03-08", "Shop", "-15.00", "t2")
TAUGHT = "Fecha;Concepto;Importe;Saldo\n10/03/2026;TRANSFERENCIA DE JANE DOE;100,00;105,00\n13/03/2026;Cinema;-5,00;100,00\n"
ALL = (IMAGIN, REVOLUT, TR, TAUGHT)


@pytest.fixture
def c(new):  # noqa: F811
    return new.app.test_client()


def post(c, url, code=200, **body):
    r = c.post(f"/api/{url}", json=body)
    assert r.status_code == code, r.json
    return r.json


def say(c, q, mine=True):
    return post(c, "import/own", ids=[i for p in q["pairs"] for i in p["ids"]], names=q["names"], mine=mine)


def answer_all(c, p, mine=True):
    while p.get("own"):
        p = say(c, p["own"][0], mine)
    return p


def commit(c, p, code=200, balances=None, **over):
    """What the page sends: the bank's balance if the file has it, and what the user typed if not."""
    asked = {o["account"]: o["balance"] for o in p.get("openings", [])}
    return post(c, "import/commit", code, batch_id=p["batch_id"], overrides={**{e["id"]: {"kind": "income"} for e in p["entries"] if e["ask"] and e["needs_input"] and e["status"] == "new"}, **over},
                repairs=[r["entry_id"] for r in p["repairs"]], balances={**asked, **(balances or {})})


def data(c):
    return c.get("/api/data").json


def balance(c, name):
    return next(a["balance"] for a in data(c)["accounts"] if a["account"] == name)


def moves(c):
    return sorted((t["from"], t["to"], t["amount"]) for t in data(c)["transfers"])


def totals(c):
    d = data(c)
    return round(sum(e["amount"] for e in d["expenses"]), 2), round(sum(i["amount"] for i in d["incomes"]), 2)


EVERYTHING = [("ImaginBank", "My bank", 100.0), ("ImaginBank", "Revolut", 300.0), ("ImaginBank", "Trade Republic", 400.0)]
SPENT, EARNED = 100.0, 1500.0                # 50 + 10 + 20 + 15 + 5, and only the salary


# ------------------------------------------------------------------ all the banks at once
@pytest.mark.parametrize("name", [None, "Jane Doe"])
def test_the_transfers_between_four_banks_are_neither_spending_nor_income(c, name):
    if name:
        post(c, "rules/you", names=[name])
    p = teach(c, send(c, *ALL))
    if name:
        assert "own" not in p and "who" not in p
    else:
        q, = p["own"]                       # one question for the three, and not one about Sam
        assert {n.lower() for n in q["names"]} == {"jane doe"} and len(q["pairs"]) == 3
        p = say(c, q)
        assert "own" not in p and "who" not in p
    commit(c, p)
    assert moves(c) == EVERYTHING and totals(c) == (SPENT, EARNED)
    assert c.get("/api/rules").json["you"]["names"] in ([ME], ["Jane Doe"])
    for f in ALL:
        assert send(c, f)["summary"]["new"] == 0


def test_no_means_that_they_are_what_they_were_and_it_is_not_asked_again(c):
    p = teach(c, send(c, *ALL))
    p = say(c, p["own"][0], mine=False)
    assert "own" not in p and ME not in [n.upper() for n in p.get("who", [])]
    commit(c, p)
    assert moves(c) == [] and totals(c) == (SPENT + 800, EARNED + 800)


def test_without_any_name_each_pair_is_asked_on_its_own(c):
    out, back = I_HEAD + "TRASPASO;03/03/2026;-300,00EUR;0,00EUR\n", TAUGHT.replace("TRANSFERENCIA DE JANE DOE;100,00;105,00", "TRANSFERENCIA;300,00;305,00").replace("-5,00;100,00", "-5,00;300,00").replace("10/03", "04/03")
    p = teach(c, send(c, out.replace("TRASPASO", "TRANSF. EMITIDA"), back))
    q, = p["own"]
    assert q["names"] == [] and (q["pairs"][0]["from"], q["pairs"][0]["to"]) == ("ImaginBank", "My bank")
    p = say(c, q)
    commit(c, p)
    assert moves(c) == [("ImaginBank", "My bank", 300.0)] and c.get("/api/rules").json["you"]["names"] == []


@pytest.mark.parametrize("text", ["REVOLUT**1111*", "Revolut*1111 Dublin"])
def test_a_top_up_with_the_card_of_the_other_bank(c, text):
    top = R_HEAD + revolut("03-04", "Recarga de *1111", "300", "300", kind="Topup")
    p = send(c, I_HEAD + f"{text};03/03/2026;-300,00EUR;0,00EUR\n", top)
    commit(c, p)
    assert moves(c) == [("ImaginBank", "Revolut", 300.0)] and totals(c) == (0, 0)


def test_two_people_who_send_the_same_amount_are_not_a_transfer(c):
    p = send(c, R_HEAD + revolut("03-04", f"To {PAL}", "-30", "0", kind="Transfer"),
             TR_HEAD + card("03-04", "Incoming transfer from Pat Partner", "30.00", "x1", type="TRANSFER_INSTANT_INBOUND", who="Pat Partner"))
    assert "own" not in p and set(p["who"]) == {PAL, "Pat Partner"}
    p = post(c, "import/own", nobody=True)
    assert "who" not in p


# ------------------------------------------------------------------ one bank after another
@pytest.mark.parametrize("order", [(0, 1, 2, 3), (3, 2, 1, 0), (1, 0, 3, 2)])
@pytest.mark.parametrize("name", [None, "Jane Doe"])
def test_the_same_result_whatever_the_order(c, order, name):
    if name:
        post(c, "rules/you", names=[name])
    for n in order:
        p = send(c, ALL[n])
        if p.get("unknown"):
            p = teach(c, p)
        p = answer_all(c, p)
        waits = {e["id"]: {"from": e["from"] or "?", "to": e["to"] or "?"} for e in p["entries"] if e["kind"] == "transfer" and e["needs_input"]}
        commit(c, p, **waits, balances={"Trade Republic": 385})
    assert moves(c) == EVERYTHING and totals(c) == (SPENT, EARNED)
    assert c.get("/api/status").json.get("open_transfers", 0) == 0
    assert (balance(c, "ImaginBank"), balance(c, "Revolut"), balance(c, "Trade Republic"), balance(c, "My bank")) == (850, 280, 385, 100)
    for f in ALL:                           # the two rows are behind each transfer
        assert send(c, f)["summary"]["new"] == 0


def test_a_transfer_to_a_bank_that_is_not_here_waits_for_it(c):
    post(c, "rules/you", names=["Jane Doe"])
    p = send(c, REVOLUT)
    e, = [e for e in p["entries"] if e["kind"] == "transfer"]
    assert e["needs_input"] and e["from"] is None
    commit(c, p, 400)
    done = commit(c, p, **{e["id"]: {"from": "?"}})
    assert moves(c) == [("", "Revolut", 300.0)] and totals(c) == (30, 0) and c.get("/api/status").json.get("open_transfers", 0) == 1
    assert send(c, REVOLUT)["summary"]["new"] == 0

    p = send(c, IMAGIN)
    r, = p["repairs"]
    assert r["half"] and r["amount"] == 300
    second = post(c, "import/commit", batch_id=p["batch_id"])            # even if the page does not repeat it
    assert ("ImaginBank", "Revolut", 300.0) in moves(c) and c.get("/api/status").json.get("open_transfers", 0) == 0
    post(c, "history/undo", 409, id=done["action_id"])
    post(c, "history/undo", id=second["action_id"])
    assert moves(c) == [("", "Revolut", 300.0)] and send(c, REVOLUT)["summary"]["new"] == 0


def test_both_statements_again_after_one_of_them_was_waiting(c):
    post(c, "rules/you", names=["Jane Doe"])
    p = send(c, REVOLUT)
    commit(c, p, **{e["id"]: {"from": "?"} for e in p["entries"] if e["kind"] == "transfer"})
    p = send(c, REVOLUT, IMAGIN)
    assert not [e for e in p["entries"] if e["amount"] == 300 and e["needs_input"]]
    commit(c, p)
    assert ("ImaginBank", "Revolut", 300.0) in moves(c) and len(moves(c)) == 1


def test_the_other_account_can_be_said_later_by_hand(c):
    post(c, "rules/you", names=["Jane Doe"])
    p = send(c, REVOLUT)
    commit(c, p, **{e["id"]: {"from": "?"} for e in p["entries"] if e["kind"] == "transfer"})
    cash = post(c, "accounts/save", name="Cash", type="cash")["record"]["id"]
    t, = data(c)["transfers"]
    done = post(c, "transactions/complete", id=t["id"], account=cash)
    assert moves(c) == [("Cash", "Revolut", 300.0)] and send(c, REVOLUT)["summary"]["new"] == 0
    post(c, "transactions/complete", 409, id=data(c)["transfers"][0]["id"], account=cash)
    post(c, "history/undo", id=done["action_id"])
    assert moves(c) == [("", "Revolut", 300.0)]


def test_what_was_saved_as_spending_becomes_the_transfer_when_the_other_bank_arrives(c):
    p = send(c, REVOLUT.replace("Transfer from", "To").replace(",300,0", ",-300,0"))
    assert ME in p["who"] and "own" not in p
    commit(c, p)
    assert totals(c)[0] == 330
    p = send(c, TR.replace("400.00", "300.00").replace("03-07", "03-05"))
    q, = p["own"]
    p = say(c, q)
    commit(c, p, balances={"Trade Republic": None})
    assert moves(c) == [("Revolut", "Trade Republic", 300.0)] and totals(c) == (45, 0)


# ------------------------------------------------------------------ the opening balance
def test_the_balance_is_the_one_of_the_bank_from_the_first_statement(c):
    p = send(c, IMAGIN, TR)
    assert {o["account"]: o["balance"] for o in p["openings"]} == {"ImaginBank": 850.0, "Trade Republic": None}
    p = answer_all(c, p)
    done = commit(c, p)
    assert balance(c, "ImaginBank") == 850
    assert [x["account"] for x in c.get("/api/status").json.get("no_balance", [])] == ["Trade Republic"]
    account = next(a for a in data(c)["accounts"] if a["account"] == "Trade Republic")
    post(c, "accounts/balance", id=account["id"], amount="1.000,50", date="2026-03-08")
    assert balance(c, "Trade Republic") == 1000.5 and c.get("/api/status").json.get("no_balance", []) == []
    later = send(c, TR_HEAD + card("03-20", "Shop", "-0.50", "t9"))
    assert "openings" not in later
    commit(c, later)
    assert balance(c, "Trade Republic") == 1000


def test_undoing_the_first_import_leaves_nothing_behind(c):
    p = send(c, IMAGIN)
    post(c, "history/undo", id=commit(c, p)["action_id"])
    assert balance(c, "ImaginBank") == 0
    commit(c, send(c, IMAGIN))
    assert balance(c, "ImaginBank") == 850


def test_an_older_statement_does_not_change_the_balance_of_today(c):
    commit(c, send(c, IMAGIN))
    old = I_HEAD + "SUPERMERCADO;20/02/2026;-30,00EUR;200,00EUR\nBAR;10/02/2026;-20,00EUR;230,00EUR\n"
    p = send(c, old)
    r, = p["reconcile"]
    assert r["diff"] == 0 and "openings" not in p
    done = commit(c, p)
    assert balance(c, "ImaginBank") == 850 and data(c)["accounts"][0]["initialAmount"] == 250
    post(c, "history/undo", id=done["action_id"])
    assert balance(c, "ImaginBank") == 850 and data(c)["accounts"][0]["initialAmount"] == 200


def test_an_opening_balance_that_the_user_wrote_is_theirs(c):
    aid = post(c, "accounts/save", name="ImaginBank", type="checking", bank="imaginbank", opening_balance="77")["record"]["id"]
    p = send(c, IMAGIN)
    assert "openings" not in p and p["reconcile"][0]["diff"] == -123
    commit(c, p)
    done = post(c, "accounts/balance", id=aid, amount="850", date="2026-03-12")
    assert balance(c, "ImaginBank") == 850
    post(c, "history/undo", id=done["action_id"])
    assert balance(c, "ImaginBank") == 727
