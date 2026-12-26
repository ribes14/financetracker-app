import json

from ft.readers import find_reader
from ft.planner import build_plan
from ft.util import decode_bytes, parse_number

RULES = {
    "own_names": ["Jane Doe"],
    "own_ibans": {},
    "revolut": {
        "card_topups": {"1111": "ImaginBank"},
        "pockets": [{"match": "liquidez", "account": "Liquidity (Paid Account)"}],
        "self_transfer_hints": {"To JANE DOE": "MyInvestor", "To Jane Doe": "Trade Republic"},
    },
    "imaginbank": {"links": [{"match": "Revolut**9999", "account": "Revolut"}], "income_labels": {"TRANSFER. EN DIV.": "Dividend"}, "ambiguous": ["UNCLEAR THING"]},
    "people": {"PAT PARTNER": {"label": "Pat"}},
    "match_window_days": 3,
    "_learned_hints": [],
}

REVOLUT = (
    "Tipo,Producto,Fecha de inicio,Fecha de finalización,Descripción,Importe,Comisión,Divisa,State,Saldo\n"
    "Pago con tarjeta,Actual,2026-09-01 15:31:43,2026-09-02 13:34:14,Decathlon,-9.98,0.01,EUR,COMPLETADO,30.32\n"
    "Transferir,Actual,2026-09-02 19:12:21,2026-09-02 19:12:23,To Jane Doe,-5220,0,EUR,COMPLETADO,25.00\n"
    "Transferir,Actual,2026-09-03 20:55:03,2026-09-03 20:55:04,To JANE DOE,-550,0,EUR,COMPLETADO,24.00\n"
    "Recargas,Actual,2026-09-03 20:39:11,2026-09-03 20:48:07,Recarga de *1111,861,0,EUR,COMPLETADO,900.00\n"
    "Transferir,Actual,2026-09-04 10:00:00,2026-09-04 10:00:00,Desde EUR Liquidez (X),200,0,EUR,COMPLETADO,1100.00\n"
    "Transferir,Actual,2026-10-17 18:25:30,2026-10-17 18:25:31,Transferencia de PAT PARTNER,66,0,EUR,COMPLETADO,1166.00\n"
    "Transferir,Actual,2026-10-23 10:50:40,2026-10-23 10:50:41,Transferencia a PAT PARTNER,-5.34,0,EUR,COMPLETADO,1160.66\n"
    "Pago con tarjeta,Actual,2026-10-24 10:50:40,2026-10-24 10:50:41,Shop,-5,0,EUR,REVERTIDO,1160.66\n"
    "Transferir,Actual,2026-10-25 10:00:00,2026-10-25 10:00:00,To Jane Doe,-77,0,EUR,COMPLETADO,1083.66\n"
)
IMAGIN = (
    "IBAN;Saldo disponible;Periodo\n"
    "ES0000000000000000000000;100,00;01/09/2026 - 07/11/2026\n"
    "Concepto;Fecha;Importe;Saldo disponible\n"
    "Revolut**9999*;03/09/2026;-861,00EUR;100,00EUR\n"
    "BIZUM ENVIADO;02/09/2026;-64,00EUR;961,00EUR\n"
    "TRANSFER. EN DIV.;02/09/2026;62,82EUR;1.025,00EUR\n"
)
TR = (
    '"datetime","date","account_type","category","type","asset_class","name","symbol","shares","price","amount","fee","tax","currency","original_amount","original_currency","fx_rate","description","transaction_id","counterparty_name","counterparty_iban","payment_reference","mcc_code"\n'
    '"2026-09-02T17:15:37.721824Z","2026-09-02","DEFAULT","CASH","TRANSFER_INSTANT_INBOUND","","Jane Doe","","","","5220.000000","","","EUR","","","","Incoming transfer from Jane Doe (ES11)","id1","Jane Doe","ES1100000000000000000001","",""\n'
    '"2026-09-03T18:22:46.039Z","2026-09-03","DEFAULT","TRADING","BUY","FUND","World ETF","IE0","0.04","24","-50.00","-1.00","","EUR","","","","Buy trade","id2","","","",""\n'
    '"2026-09-03T18:25:06.236Z","2026-09-03","DEFAULT","CASH","REFERRAL","","","","","","10.000000","","-1.90","EUR","","","","Onboarding cash reward","id3","","","",""\n'
    '"2026-09-05T18:25:06.236Z","2026-09-05","DEFAULT","CASH","TRANSFER_INSTANT_INBOUND","","Someone Else","","","","30.000000","","","EUR","","","","Incoming transfer from Someone Else","id4","Someone Else","ES2200000000000000000002","",""\n'
    '"2026-09-06T18:25:06.236Z","2026-09-06","DEFAULT","CASH","WEIRD_NEW_TYPE","","x","","","","-3.00","","","EUR","","","","mystery","id5","","","",""\n'
)


def plan(existing=None, files=None, rules=RULES):
    files = files or [("r.csv", REVOLUT.encode()), ("i.csv", IMAGIN.encode()), ("t.csv", TR.encode())]
    return build_plan(files, json.loads(json.dumps(rules)), existing or {})


def find(p, text, **kw):
    r = [e for e in p["entries"] if text in e["description"] and all(e.get(k) == v for k, v in kw.items())]
    assert r, f"no entry containing {text!r}"
    return r


# ------------------------------------------------------------------ detection / parsing
def test_detects_each_bank_from_content():
    assert find_reader(REVOLUT).name == "Revolut"
    assert find_reader(IMAGIN).name == "ImaginBank"
    assert find_reader(TR).name == "Trade Republic"
    assert find_reader("a,b,c\n1,2,3") is None


def test_unknown_file_is_reported_not_crashing():
    p = plan(files=[("x.csv", b"a,b,c\n1,2,3")])
    assert p["errors"] and not p["entries"]


def test_mojibake_headers_are_repaired():
    broken = REVOLUT.encode("utf-8").decode("latin-1").encode("utf-8")  # double-encoded like the real export
    assert "finalización" in decode_bytes(broken)
    p = plan(files=[("r.csv", broken)])
    assert p["files"][0]["rows"] == 8


def test_number_formats():
    assert parse_number("-1.600,00EUR", ",") == -1600.0
    assert parse_number("1,234.56", ".") == 1234.56
    assert parse_number("5220.000000", ".") == 5220.0


def test_reverted_rows_are_ignored_and_reported():
    p = plan()
    assert any("REVERTIDO" in i["reason"] for i in p["ignored"])
    assert not [e for e in p["entries"] if e["description"] == "Shop"]


# ------------------------------------------------------------------ transfers between your own accounts
def test_revolut_to_tr_is_matched_by_amount_not_just_by_name():
    t = find(plan(), "To Jane Doe", amount=5220.0)[0]
    assert (t["from"], t["to"], t["conf"]) == ("Revolut", "Trade Republic", "matched")
    assert len(t["sources"]) == 2            # one transfer built from both statements, not two


def test_uppercase_convention_used_when_no_counterpart_statement():
    t = find(plan(), "To JANE DOE", amount=550.0)[0]
    assert (t["from"], t["to"], t["conf"]) == ("Revolut", "MyInvestor", "rule")


def test_hint_is_overridden_when_other_statement_disagrees():
    # title-case rule says Trade Republic; make the TR statement show nothing but add an exact-amount inbound
    # on another account via learned IBAN -> the matcher must trust the evidence over the naming rule.
    rules = json.loads(json.dumps(RULES))
    rules["revolut"]["self_transfer_hints"]["To Jane Doe"] = "MyInvestor"   # wrong hint
    t = find(plan(rules=rules), "To Jane Doe", amount=5220.0)[0]
    assert t["to"] == "Trade Republic" and t["conf"] == "matched"
    assert any("naming rule said MyInvestor" in n for n in t["notes"])


def test_card_topup_and_imagin_link_become_one_transfer():
    ts = [e for e in plan()["entries"] if e["kind"] == "transfer" and e["amount"] == 861.0]
    assert len(ts) == 1 and (ts[0]["from"], ts[0]["to"]) == ("ImaginBank", "Revolut")


def test_pocket_transfer():
    t = find(plan(), "EUR Liquidez")[0]
    assert (t["from"], t["to"]) == ("Liquidity (Paid Account)", "Revolut")


def test_unknown_destination_needs_input_not_a_silent_guess():
    t = find(plan(), "To Jane Doe", amount=77.0)[0]    # title-case hint -> TR, but TR statement has no 77
    assert t["to"] == "Trade Republic" and t["conf"] == "rule"
    rules = json.loads(json.dumps(RULES))
    rules["revolut"]["self_transfer_hints"] = {}
    t = find(plan(rules=rules), "To Jane Doe", amount=77.0)[0]
    assert t["conf"] == "needs_input" and t["needs_input"] and t["to"] is None


def test_iban_is_learned_from_a_confirmed_pair():
    assert plan()["learn_ibans"] == {"ES1100000000000000000001": "Revolut"}


# ------------------------------------------------------------------ other people are NOT own transfers
def test_partner_transfers_are_income_and_expense():
    p = plan()
    inc = find(p, "de PAT PARTNER")[0]
    exp = find(p, "a PAT PARTNER")[0]
    assert (inc["kind"], inc["account"], inc["person"]) == ("income", "Revolut", "Pat")
    assert (exp["kind"], exp["person"]) == ("expense", "Pat")


def test_tr_inbound_from_a_stranger_is_income_not_transfer():
    e = find(plan(), "Someone Else")[0]
    assert e["kind"] == "income" and e["account"] == "Trade Republic"


# ------------------------------------------------------------------ no silent drops
def test_tr_referral_is_imported_with_tax():
    e = find(plan(), "Onboarding")[0]
    assert (e["kind"], e["amount"], e["gross_amount"], e["withholding_tax"]) == ("income", 8.1, 10.0, 1.9)


def test_unknown_tr_type_is_imported_but_flagged():
    e = find(plan(), "mystery")[0]
    assert e["kind"] == "expense" and any("unrecognised" in n for n in e["notes"])


def test_dividend_label_is_plain_income():
    e = find(plan(), "TRANSFER. EN DIV.")[0]
    assert (e["kind"], e["conf"], e["notes"]) == ("income", "certain", [])


def test_ambiguous_imagin_concept_is_flagged():
    imagin = IMAGIN + "UNCLEAR THING;02/09/2026;5,00EUR;1.030,00EUR\n"
    e = find(plan(files=[("i.csv", imagin.encode())]), "UNCLEAR THING")[0]
    assert e["conf"] == "check"


def test_tr_buy_creates_wallet_transfer_and_fee():
    p = plan()
    t = find(p, "Buy World ETF")[0]
    assert (t["from"], t["to"], t["amount"]) == ("Trade Republic", "Trade Republic - Wallet", 50.0)
    assert find(p, "Fee - World ETF")[0]["amount"] == 1.0


# ------------------------------------------------------------------ re-importing must not duplicate
def _existing_from(p):
    ex = {"expenses": [], "incomes": [], "transfers": [], "accounts": []}
    for e in p["entries"]:
        if e["kind"] == "transfer":
            ex["transfers"].append({"transaction": e["description"], "amount": e["amount"], "date": e["date"], "from": e["from"], "to": e["to"]})
        else:
            ex[e["kind"] + "s"].append({e["kind"]: e["description"], "amount": e["amount"], "date": e["date"], "account": e["account"]})
    return ex


def test_second_import_of_same_files_is_all_duplicates():
    first = plan()
    again = plan(existing=_existing_from(first))
    assert again["summary"]["new"] == 0, [e for e in again["entries"] if e["status"] == "new"]


def test_counterpart_statement_uploaded_later_does_not_duplicate_transfer():
    only_revolut = plan(files=[("r.csv", REVOLUT.encode())])
    existing = _existing_from(only_revolut)
    later = plan(existing=existing)
    t = [e for e in later["entries"] if e["kind"] == "transfer" and e["amount"] == 5220.0]
    assert len(t) == 1 and t[0]["status"] == "duplicate"


def test_legacy_rewritten_descriptions_still_dedupe():
    # old importer stored transfers as 'Transfer ImaginBank to Revolut' and shifted dates by a day
    ex = {"transfers": [{"transaction": "Transfer ImaginBank to Revolut", "amount": 861.0, "date": "2026-09-04T00:00:00",
                         "from": "ImaginBank", "to": "Revolut"}]}
    t = [e for e in plan(existing=ex)["entries"] if e["kind"] == "transfer" and e["amount"] == 861.0][0]
    assert t["status"] == "duplicate"


def test_old_transfer_with_missing_account_is_proposed_for_repair():
    ex = {"transfers": [{"id": "abc", "transaction": "Transferencia de PAT PARTNER", "amount": 66.0,
                         "date": "2026-10-17T00:00:00", "from": "", "to": "Revolut"}],
          "accounts": [{"account": "Revolut", "balance": 1166.0}]}
    p = plan(existing=ex)
    assert p["repairs"] and p["repairs"][0]["transfer_id"] == "abc"
    rec = [r for r in p["reconcile"] if r["account"] == "Revolut"][0]
    assert rec["bank_balance"] == 1083.66


# ------------------------------------------------------------------ reconciliation
def test_reconcile_compares_bank_balance_with_projected_dashboard():
    ex = {"accounts": [{"account": "ImaginBank", "balance": 0.0}, {"account": "Revolut", "balance": 0.0}]}
    p = plan(existing=ex)
    imagin = [r for r in p["reconcile"] if r["account"] == "ImaginBank"][0]
    assert imagin["bank_balance"] == 100.0 and imagin["projected"] is not None


# ------------------------------------------------------------------ overlapping statements
def test_overlapping_statements_do_not_double_count():
    lines = REVOLUT.splitlines()
    older = "\n".join(lines[:6]) + "\n"            # header + first 5 rows
    newer = "\n".join([lines[0]] + lines[3:]) + "\n"  # header + rows 3.. (overlaps rows 3-5)
    both = plan(files=[("a.csv", older.encode()), ("b.csv", newer.encode())])
    single = plan(files=[("r.csv", REVOLUT.encode())])
    key = lambda e: (e["kind"], e["date"], e["amount"], e["description"])
    assert sorted(map(key, both["entries"])) == sorted(map(key, single["entries"]))


def test_identical_rows_inside_one_file_are_both_kept():
    row = "Pago con tarjeta,Actual,2026-09-01 15:31:43,2026-09-02 13:34:14,Coffee,-2.00,0,EUR,COMPLETADO,10\n"
    head = REVOLUT.splitlines()[0] + "\n"
    p = plan(files=[("r.csv", (head + row + row).encode())])
    assert len([e for e in p["entries"] if e["description"] == "Coffee"]) == 2
