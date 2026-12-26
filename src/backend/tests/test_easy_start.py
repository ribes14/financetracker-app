"""From the files to your money without answering anything: every account of Revolut, top-ups, and what the app decides on its own.
Synthetic data only."""
import pytest

from ft.readers.base import is_company
from ft.readers.revolut import parse, pot
from ft.shops import guess
from tests.test_first_start import balance, c, commit, data, moves, post, totals  # noqa: F401 (fixture)
from tests.test_new_installation import new  # noqa: F401 (fixture)
from tests.test_sqlite import I_HEAD, R_HEAD, revolut, send


def aside(product, *rows):
    return "".join(r.replace(",Current,", f",{product},") for r in rows)


MAIN = revolut("09-01", "Payment from ACME SL", "2000", "2000", kind="Topup") + revolut("09-02", "To EUR Savings", "-500", "1500", kind="Transfer") \
    + revolut("09-03", "To Flexible Cash Funds", "-300", "1200", kind="Transfer") + revolut("09-04", "Mercadona", "-40", "1160") \
    + revolut("09-05", "Apple Pay top-up", "100", "1260", kind="Topup") + revolut("09-06", "From EUR Savings", "50", "1310", kind="Transfer") \
    + revolut("09-07", "Transfer from SAM SMITH", "15", "1325", kind="Transfer")
SAVINGS = aside("Savings", revolut("09-02", "From Current account", "500", "500", kind="Transfer"), revolut("09-04", "Interest earned", "1", "501", kind="Interest"),
                revolut("09-06", "To Current account", "-50", "451", kind="Transfer"))
FUND = aside("Investments", revolut("09-03", "From Current account", "300", "300", kind="Transfer"))
INSIDE = [("", "Revolut", 100.0), ("Revolut", "Revolut - Flexible Cash Funds", 300.0), ("Revolut", "Revolut - Savings", 500.0), ("Revolut - Savings", "Revolut", 50.0)]


def names(c):  # noqa: F811
    return {a["account"]: (a["type"], a["balance"]) for a in data(c)["accounts"]}


def direct(c, *files, **more):  # noqa: F811
    """What the page does with the first statement: nobody answers anything."""
    p = send(c, *files)
    assert p["summary"]["needs_input"] == 0 and not p["unassigned"], p
    return p, post(c, "import/commit", batch_id=p["batch_id"], balances={o["account"]: o["balance"] for o in p.get("openings", [])}, **more)


# ------------------------------------------------------------------ the accounts of Revolut
def test_a_file_with_every_account(c):  # noqa: F811
    p, _ = direct(c, R_HEAD + MAIN + SAVINGS + FUND)
    assert not p["ignored"] and p["summary"]["new"] == 8
    assert names(c) == {"Revolut": ("checking", 1325), "Revolut - Savings": ("savings", 451), "Revolut - Flexible Cash Funds": ("savings", 300)}
    assert moves(c) == INSIDE and totals(c) == (40, 2016)
    again = send(c, R_HEAD + MAIN + SAVINGS + FUND)
    assert again["summary"]["new"] == 0 and len(names(c)) == 3


@pytest.mark.parametrize("order", [(0, 1, 2), (2, 1, 0), (1, 0, 2)])
def test_one_file_for_each_account_in_any_order(c, order):  # noqa: F811
    files = [R_HEAD + x for x in (MAIN, SAVINGS, FUND)]
    for n in order:
        direct(c, files[n])
    d = data(c)
    assert totals(c) == (40, 2016) and sorted(a["balance"] for a in d["accounts"]) == [300, 451, 1325]
    assert len([t for t in d["transfers"] if t["from"] and t["to"]]) == 3 and len(d["transfers"]) == 4
    assert sum(send(c, f)["summary"]["new"] for f in files) == 0


def test_the_main_account_alone_is_enough_to_know_what_is_yours(c):  # noqa: F811
    p, _ = direct(c, R_HEAD + MAIN)
    assert moves(c) == INSIDE and totals(c) == (40, 2015) and balance(c, "Revolut") == 1325
    status = c.get("/api/status").json
    assert [b["bank"] for b in status["banks"]] == ["Revolut"]                      # the savings do not ask for a statement of their own
    assert {a["account"] for a in status["no_balance"]} == {"Revolut - Savings", "Revolut - Flexible Cash Funds"}


def test_cancelling_leaves_no_account_behind(c):  # noqa: F811
    send(c, R_HEAD + MAIN)
    c.post("/api/import/clear")
    assert names(c) == {}


def test_savings_with_another_name_go_on_being_the_same(c):  # noqa: F811
    direct(c, R_HEAD + MAIN)
    a = next(a for a in data(c)["accounts"] if a["account"] == "Revolut - Savings")
    post(c, "accounts/save", id=a["id"], name="Rainy day", type="savings", bank="revolut")
    direct(c, R_HEAD + revolut("09-20", "To EUR Savings", "-10", "1315", kind="Transfer"))
    assert ("Revolut", "Rainy day", 10.0) in moves(c) and len(names(c)) == 3


@pytest.mark.parametrize("text, kind, name", [
    ("To EUR Savings", "Transfer", "Savings"), ("To pocket EUR Holidays from EUR", "Transfer", "Holidays"), ("A EUR Vacaciones", "Transferir", "Vacaciones"),
    ("Al fondo monetario", "Transferencias", "fondo monetario"), ("Pocket Withdrawal", "Transfer", "Pocket"), ("To Instant Access Savings", "TRANSFER", "Instant Access Savings"),
    ("To JANE DOE", "Transfer", None), ("Savings Books Ltd", "Card Payment", None), ("Transfer from SAM SMITH", "Transfer", None)])
def test_how_the_bank_writes_its_own_accounts(text, kind, name):
    leg, = parse(R_HEAD + revolut("09-01", text, "-5", "5", kind=kind)).legs
    assert pot(leg) == name


def test_the_interest_counts_only_if_it_is_paid_in_this_account():
    first = revolut("09-01", "Shop", "-10", "90")
    paid, told = (parse(R_HEAD + first + revolut("09-02", "Interest", "1", balance, kind="Interest")) for balance in ("91", "90"))
    assert (len(paid.legs), len(told.legs)) == (2, 1)


# ------------------------------------------------------------------ top-ups and people
def test_a_top_up_is_not_income_and_waits_for_the_other_bank(c):  # noqa: F811
    direct(c, R_HEAD + revolut("09-05", "Apple Pay top-up", "100", "100", kind="Topup"))
    assert moves(c) == [("", "Revolut", 100.0)] and totals(c) == (0, 0)
    direct(c, I_HEAD + "REVOLUT**1111*;04/09/2026;-100,00EUR;20,00EUR\n")
    assert moves(c) == [("ImaginBank", "Revolut", 100.0)] and totals(c) == (0, 0)


def test_what_a_company_pays_is_income_and_is_not_asked_later(c):  # noqa: F811
    direct(c, R_HEAD + MAIN)
    assert [i["description"] for i in c.get("/api/cleanup").json["items"]] == ["Transfer from SAM SMITH"]
    assert [is_company(n) for n in ("ACME SL", "ACME, S.L.", "Example Ltd", "Sam Smith", "Salma Salas")] == [True, True, True, False, False]


def test_a_payment_with_your_name_is_yours(c):  # noqa: F811
    post(c, "rules/you", names=["Jane Doe"])
    direct(c, R_HEAD + revolut("09-01", "Payment from JANE DOE", "80", "80", kind="Topup"))
    assert moves(c) == [("", "Revolut", 80.0)]


def test_a_rule_of_yours_counts_more(c):  # noqa: F811
    direct(c, R_HEAD + revolut("09-01", "Shop", "-1", "99"))
    post(c, "rules/save", text="Apple Pay top-up", match="contains", result="income", direction="in")
    p = send(c, R_HEAD + revolut("09-05", "Apple Pay top-up", "100", "199", kind="Topup"))
    assert p["entries"][0]["kind"] == "income"


# ------------------------------------------------------------------ categories from the first day
def test_the_first_statement_brings_the_categories(c):  # noqa: F811
    direct(c, R_HEAD + revolut("09-01", "Mercadona", "-10", "90") + revolut("09-02", "Uber *Eats", "-12", "78") + revolut("09-03", "Zzyzx", "-3", "75")
           + revolut("09-04", "To SAM SMITH", "-5", "70", kind="Transfer") + revolut("09-05", "Unknown Store", "7", "77", kind="Card Refund"))
    got = {e["expense"]: e["category"] for e in data(c)["expenses"]}
    assert got == {"Mercadona": "Groceries", "Uber *Eats": "Dining", "Zzyzx": "Uncategorized", "To SAM SMITH": "People", "Refund - Unknown Store": "Uncategorized"}


def test_what_you_chose_counts_more_than_the_list(c):  # noqa: F811
    direct(c, R_HEAD + revolut("09-01", "Mercadona", "-10", "90"))
    e, = data(c)["expenses"]
    post(c, "transactions/edit", section="expenses", id=e["id"], category="Dining")
    assert send(c, R_HEAD + revolut("09-08", "Mercadona", "-4", "86"))["entries"][0]["category"] == "Dining"


@pytest.mark.parametrize("text, category", [
    ("COMPRA MERCADONA VALENCIA", "Groceries"), ("Dia", "Groceries"), ("Diana", None), ("Barcelona", None), ("Bar Paco", "Going out"), ("Uber", "Transit"),
    ("Zara Home", "Household"), ("Zara", "Clothing"), ("Repsol", "Fuel"), ("NETFLIX.COM", "Subscriptions"), ("Fee - x", "Fees and taxes"), ("BIZUM ENVIADO", "People"), ("Kiosk", None)])
def test_well_known_shops(text, category):
    from ft.groups import STARTER
    assert guess(text, [name for *_, some in STARTER for name, *_ in some]) == category


def test_a_shop_of_a_category_that_you_do_not_have_stays_without_one():
    assert guess("Mercadona", ["Rent"]) is None and guess("Mercadona", ["Comida"]) == "Comida" and guess("Xyz", ["Groceries"], "5411") == "Groceries"
