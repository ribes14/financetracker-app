"""Own transfers seen from a bank that does not say who the other side is. Synthetic data only."""
from ft.planner import build_plan
from tests.test_engine import RULES

R_HEAD = "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
R_OUT = R_HEAD + "Transfer,Current,2026-10-20 09:00:00,2026-10-20 09:00:00,To JANE DOE,-88.40,0,EUR,COMPLETED,0\n"
I_HEAD = "Concepto;Fecha;Importe;Saldo disponible\n"
I_IN = I_HEAD + "TRANSFER INMEDIATA;20/10/2026;88,40EUR;120,00EUR\n"
STORED = {"transfers": [{"transaction": "x", "amount": 88.40, "date": "2026-10-20", "from": "Revolut", "to": "ImaginBank"}]}


def plan(*texts, existing=None):
    return build_plan([(f"{n}.csv", t.encode()) for n, t in enumerate(texts)], RULES, existing or {})["entries"]


def test_anonymous_inflow_is_the_other_half_and_beats_the_naming_guess():
    (e,) = plan(R_OUT, I_IN)
    assert (e["kind"], e["from"], e["to"], e["conf"], e["account"]) == ("transfer", "Revolut", "ImaginBank", "matched", None)


def test_anonymous_inflow_alone_stays_income():
    (e,) = plan(I_IN)
    assert (e["kind"], e["status"]) == ("income", "new")


def test_different_amount_or_far_date_is_not_paired():
    assert len(plan(R_OUT, I_IN.replace("88,40", "88,41"))) == 2
    assert len(plan(R_OUT, I_IN.replace("20/10", "06/10"))) == 2


def test_two_anonymous_rows_are_never_paired_with_each_other():
    out = I_HEAD + "TRANSFER INMEDIATA;20/10/2026;-50,00EUR;1,00EUR\nTRANSFER INMEDIATA;20/10/2026;50,00EUR;51,00EUR\n"
    assert sorted(e["kind"] for e in plan(out)) == ["expense", "income"]


def test_stored_transfer_is_recognised_from_either_statement_alone():
    for text in (R_OUT, I_IN):                      # wrong guess (MyInvestor) / anonymous row
        (e,) = plan(text, existing=STORED)
        assert (e["status"], e["from"], e["to"]) == ("duplicate", "Revolut", "ImaginBank")


def test_one_stored_transfer_only_hides_one_row():
    twice = R_OUT + R_OUT[len(R_HEAD):]
    assert sorted(e["status"] for e in plan(twice, existing=STORED)) == ["duplicate", "new"]


def test_labelled_dividend_is_never_turned_into_a_transfer():
    div = I_HEAD + "TRANSFER. EN DIV.;20/10/2026;88,40EUR;120,00EUR\n"
    assert sorted(e["kind"] for e in plan(R_OUT, div)) == ["income", "transfer"]
