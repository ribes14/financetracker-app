"""Years of Revolut in one file: names that change, migrations, shared pockets. Every account ends with the money that the bank says. Synthetic data only."""
import pytest

from ft.accounts import label_key
from ft.readers.revolut import parse
from tests.test_easy_start import aside, direct, names
from tests.test_first_start import c, data, moves, totals  # noqa: F401 (fixture)
from tests.test_new_installation import new  # noqa: F401 (fixture)
from tests.test_sqlite import I_HEAD, R_HEAD, revolut


def rows(*moves_, product="Current"):
    """(day, text, amount[, type]) with the balance worked out."""
    out, now = "", 0
    for day, text, amount, *kind in moves_:
        now = round(now + amount, 2)
        out += revolut(day, text, str(amount), str(now), kind=kind[0] if kind else "Transfer")
    return out if product == "Current" else aside(product, out)


START = ("01-01", "Payment from ACME SL", 2000, "Topup")


def opening(c, name):  # noqa: F811
    return next(a["initialAmount"] for a in data(c)["accounts"] if a["account"] == name)


def test_a_fund_that_changes_its_name_is_one_account_and_what_is_left_over_is_its_interest(c):  # noqa: F811
    main = R_HEAD + rows(START, ("01-02", "Savings Vault topup", -300), ("01-20", "From Cuenta flexible", 100), ("02-02", "To Fondos Monetarios Flexibles", -200),
                         ("03-02", "From Liquidez (FMF)", 150), ("04-02", "From EUR Liquidez (FMF)", 252))
    direct(c, main)
    assert names(c) == {"Revolut": ("checking", 2002), "Revolut - Liquidez (FMF)": ("savings", 0)}
    assert totals(c) == (0, 2002) and [i["income"] for i in data(c)["incomes"] if i["amount"] == 2] == ["Interest - Liquidez (FMF)"]
    assert direct(c, main)[0]["summary"]["new"] == 0
    direct(c, R_HEAD + revolut("05-01", "To EUR Liquidez (FMF)", "-100", "1902", kind="Transfer") + revolut("06-01", "From EUR Liquidez (FMF)", "101", "2003", kind="Transfer"))
    assert names(c)["Revolut - Liquidez (FMF)"][1] == 0 and totals(c) == (0, 2003)


def test_too_much_to_be_interest_was_there_before(c):  # noqa: F811
    direct(c, R_HEAD + revolut("03-02", "From Flexible Cash Funds", "500", "500", kind="Transfer") + revolut("03-03", "To Flexible Cash Funds", "-80", "420", kind="Transfer"))
    assert names(c)["Revolut - Flexible Cash Funds"][1] == 80 and opening(c, "Revolut - Flexible Cash Funds") == 500 and totals(c) == (0, 0)


def test_equal_amounts_do_not_make_a_fund_the_account_of_the_statement(c):  # noqa: F811
    main = rows(START, ("01-02", "To Cuenta Remunerada Trips", -200), ("01-02", "To Liquidez (FMF)", -500), ("01-09", "To Cuenta Remunerada Trips", -50),
                ("01-10", "To Liquidez (FMF)", -50), ("01-12", "To Liquidez (FMF)", -70), ("01-14", "From Cuenta Remunerada Trips", 30))
    deposit = rows(("01-02", "To Cuenta Remunerada Trips", 200), ("01-09", "To Cuenta Remunerada Trips", 50), ("01-14", "From Cuenta Remunerada Trips", -30), product="Deposit")
    direct(c, R_HEAD + main + deposit)
    assert {n: b for n, (_, b) in names(c).items()} == {"Revolut": 1160, "Revolut - Cuenta Remunerada Trips": 220, "Revolut - Liquidez (FMF)": 620}


def test_an_account_that_the_bank_moves_goes_on(c):  # noqa: F811
    main = rows(START, ("01-02", "To Cuenta Remunerada Trips", -200), ("03-02", "To EUR Trips", -100), ("04-02", "From EUR Trips", 301))
    deposit = rows(("01-02", "To Cuenta Remunerada Trips", 200), ("02-02", "SavingsAccount migration [OLD] -> [NEW]", -200), ("02-03", "Closing transaction", 0), product="Deposit")
    direct(c, R_HEAD + main + deposit)
    assert {n: b for n, (_, b) in names(c).items()} == {"Revolut": 2001, "Revolut - Trips": 0} and totals(c) == (0, 2001)


def test_a_migration_that_comes_back_is_nothing_and_one_to_another_account_of_the_file_is_a_transfer():
    text = "Balance migration to another region or legal entity"
    st = parse(R_HEAD + rows(START, ("01-02", text, -40), ("01-02", text, 40)))
    assert len(st.legs) == 1 and len(st.ignored) == 2
    st = parse(R_HEAD + rows(START, ("01-02", text, -40)) + rows(("01-02", text, 40), product="Savings"))
    assert len(st.legs) == 2 and len(st.parts[0].legs) == 1


@pytest.mark.parametrize("together", [True, False])
def test_what_somebody_else_puts_in_a_pocket_does_not_leave_your_account(c, together):  # noqa: F811
    main = rows(START, ("01-02", "To pocket EUR Trips from EUR", -10), ("01-20", "To pocket EUR Trips from EUR", -10), ("01-30", "Shop", -1, "Card Payment"))
    pocket = rows(("01-02", "To pocket EUR Trips from EUR", 10), ("01-05", "Transfer from SAM SMITH", 7), ("01-06", "To pocket EUR Trips from EUR", 3),
                  ("01-08", "Transfer to SAM SMITH", -4), ("01-20", "To pocket EUR Trips from EUR", 10), product="Savings")
    for f in [R_HEAD + main + pocket] if together else [R_HEAD + main, R_HEAD + pocket]:
        direct(c, f)
    assert sorted(b for _, b in names(c).values()) == [26, 1979] and opening(c, "Revolut") == 0
    assert totals(c) == (5, 2007) and ("", next(n for n in names(c) if n != "Revolut"), 3.0) in moves(c)


def test_your_name_counts_from_the_same_import(c):  # noqa: F811
    mine = rows(START, ("01-02", "To JANE DOE", -100), ("01-09", "To JANE DOE", -60), ("01-20", "To JANE DOE", -500))
    direct(c, R_HEAD + mine, I_HEAD + "TRANSFER INMEDIATA;09/01/2026;60,00EUR;160,00EUR\nTRANSFER INMEDIATA;02/01/2026;100,00EUR;100,00EUR\n")
    assert totals(c) == (0, 2000) and ("Revolut", "", 500.0) in moves(c)


def test_what_is_changed_back_to_euros_is_not_income(c):  # noqa: F811
    direct(c, R_HEAD + rows(START, ("01-02", "Exchanged to CZK", -100, "Exchange"), ("01-09", "Exchanged to EUR", 20, "Exchange")))
    assert totals(c) == (80, 2000)


def test_names_that_are_the_same_account():
    assert {label_key(n) for n in ("Savings Vault", "Cuenta flexible", "Fondos Monetarios Flexibles", "Liquidez (FMF)", "Flexible Cash Funds", "fondo monetario")} == {"fund"}
    assert label_key("Cuenta Remunerada Trips") == label_key("Trips") and label_key("Cuenta remunerada") not in ("", "fund")
    assert "fund" not in {label_key(n) for n in ("Savings", "Holidays", "Investment account")}
