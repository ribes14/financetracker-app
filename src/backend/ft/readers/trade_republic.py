"""Trade Republic: one cash account that also buys and sells. What is bought goes to its investment account (`Leg.wallet`)."""
import csv
import io
import re
from typing import List

from ..models import Leg
from ..trades import make_trade
from ..util import norm, parse_dt, parse_number
from .base import Reader, Statement, because, charge, entry, is_own, learned_hint, own_transfer, person_label, wallet_name

NAME = "Trade Republic"


def detect(text: str) -> bool:
    h = norm(text.lstrip("\ufeff").partition("\n")[0])
    return "transactionid" in h and "datetime" in h


def parse(text: str, filename: str = "") -> Statement:
    out = Statement()
    legs = out.legs
    reader = csv.DictReader(io.StringIO(text))

    def num(v):
        return parse_number(v, ".") if v not in (None, "") else 0.0

    for n, row in enumerate(reader, start=2):
        raw_line = ",".join(str(v) for v in row.values())
        if out.is_foreign(row.get("currency"), filename, n, raw_line):
            continue
        try:
            date = parse_dt(row.get("datetime") or row.get("date") or "")
            amt = num(row.get("amount"))
            tax = abs(num(row.get("tax")))
            fee = abs(num(row.get("fee")))
        except ValueError as e:
            out.skip(filename, n, str(e), raw_line)
            continue
        t = (row.get("type") or "").strip().upper()
        category = (row.get("category") or "").strip().upper()
        name = (row.get("name") or "").strip()
        desc_raw = (row.get("description") or "").strip()
        cp_name = (row.get("counterparty_name") or "").strip()
        cp_iban = (row.get("counterparty_iban") or "").replace(" ", "").upper()
        base = dict(source=NAME, bank=READER.key, date=date, raw_type=t, counterparty=cp_name,
                    counterparty_iban=cp_iban, row=n, file=filename, ref=(row.get("transaction_id") or "").strip())

        def trade(side):
            shares, price = num(row.get("shares")), num(row.get("price"))
            return {"trade": make_trade((row.get("transaction_id") or "").strip(), date, side,
                                        (row.get("symbol") or "").strip(), name, shares, price, amt, fee, tax),
                    "withheld": tax if num(row.get("tax")) < 0 else 0.0}

        def income(desc, label):
            gross = abs(amt)
            net = max(round(gross - tax, 2), 0.0)
            legs.append(Leg(amount=net, description=desc, forced_kind="income",
                            extra={"gross_amount": gross, "withholding_tax": tax}, **base))

        has = lambda *words: any(w in (desc_raw + " " + name).lower() for w in words)

        if "CARD" in t:         # first: a shop called 'Pinterest' must not be read as 'interest'
            legs.append(Leg(amount=amt, description=name or desc_raw or "Trade Republic Expense",
                            forced_kind="expense" if amt < 0 else "refund", fee=fee,
                            extra={"mcc": (row.get("mcc_code") or "").strip()}, **base))
        elif "SAVEBACK" in t or "saveback" in (name + desc_raw).lower():
            income(desc_raw if "saveback" in desc_raw.lower() else (f"Saveback - {name}" if name else "Trade Republic Saveback"), "saveback")
        elif "INTEREST" in t or has("interest", "interés", "interes"):
            income(desc_raw if has("interest", "interés", "interes") and desc_raw else (f"Interest - {name}" if name else "Trade Republic Interest"), "interest")
        elif "DIVIDEND" in t:
            income(f"Dividend - {name}" if name else (desc_raw or "Trade Republic Dividend"), "dividend")
        elif t in ("REFERRAL",) or "REWARD" in t or "CASHBACK" in t:
            income(desc_raw or (f"Reward - {name}" if name else "Trade Republic Reward"), "reward")
        elif "TRANSFER" in t or t in ("PAY_IN", "PAYIN", "DEPOSIT", "PAY_OUT", "PAYOUT", "WITHDRAWAL", "INGRESO") or (category == "CASH" and t.endswith(("INBOUND", "OUTBOUND"))):
            inbound = ("INBOUND" in t or t in ("PAY_IN", "PAYIN", "DEPOSIT", "INGRESO")) or (amt > 0 and "OUT" not in t)
            legs.append(Leg(amount=abs(amt) if inbound else -abs(amt),
                            description=desc_raw or (f"Transfer {'from' if inbound else 'to'} {cp_name or 'unknown'}"),
                            **base))
        elif t.startswith("BUY") or t in ("SAVINGS_PLAN", "SAVINGS_PLAN_EXECUTION", "ORDER_BUY") or "SAVINGS_PLAN" in t:
            legs.append(Leg(amount=-abs(amt), description=f"Buy {name}" if name else (desc_raw or "Trade Republic Investment"),
                            forced_kind="transfer", wallet=wallet_name(NAME),
                            fee=fee, extra=trade("BUY"), **base))
        elif t.startswith("SELL") or t == "ORDER_SELL":
            legs.append(Leg(amount=abs(amt), description=f"Sell {name}" if name else (desc_raw or "Trade Republic Sale"),
                            forced_kind="transfer", wallet=wallet_name(NAME),
                            fee=fee, extra=trade("SELL"), **base))
        elif category == "CASH" and amt != 0:
            # unknown cash movement: import it (sign decides) but make the user look at it
            legs.append(Leg(amount=amt, description=desc_raw or name or t,
                            forced_kind="expense" if amt < 0 else "income",
                            note=f"unrecognised Trade Republic type '{t}' - please check", **base))
        else:
            out.skip(filename, n, f"unrecognised type '{t}'", raw_line[:160])
    return out


def _asset(leg: Leg) -> str:
    return re.sub(r"^(Buy|Sell) ", "", leg.description)


def classify(leg: Leg, rules) -> List[dict]:
    out: List[dict] = []
    if leg.forced_kind == "transfer":
        src, dst = (leg.source, leg.wallet) if leg.extra["trade"]["side"] == "BUY" else (leg.wallet, leg.source)
        e = entry("transfer", leg, **{"from": src, "to": dst, "from_conf": "certain", "to_conf": "certain"})
        e["_internal_only"] = True
        out.append(e)
    elif leg.forced_kind in ("income", "expense", "refund"):
        e = entry(leg.forced_kind, leg, account=leg.source)
        if leg.extra:
            e["gross_amount"] = leg.extra.get("gross_amount")
            e["withholding_tax"] = leg.extra.get("withholding_tax")
        out.append(e)
    else:  # bank transfer in/out of Trade Republic
        iban_acc = rules.get("own_ibans", {}).get(leg.counterparty_iban)
        if iban_acc:
            out.append(because(own_transfer(leg, iban_acc, "certain"), f"The account number is the one of {iban_acc}."))
        elif is_own(leg.counterparty, rules):
            hint = learned_hint(leg, rules)
            out.append(because(own_transfer(leg, hint, "hint"), "You told the app to remember it." if hint else "It has your name."))
        else:
            e = entry("expense" if leg.amount < 0 else "income", leg, account=leg.source)
            if leg.counterparty:
                e["person"] = person_label(leg.counterparty, rules)
                e["ask"] = leg.amount > 0
            out.append(e)
    if leg.fee > 0 and leg.forced_kind in ("transfer", "expense"):
        out.append(charge(leg, leg.fee, f"Fee - {_asset(leg)}", "fee"))
    if leg.extra.get("withheld"):
        out.append(charge(leg, leg.extra["withheld"], f"Tax - {_asset(leg)}", "tax"))
    return out


READER = Reader("trade_republic", NAME, detect, parse, classify, trades=True)
