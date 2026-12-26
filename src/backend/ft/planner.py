"""Build an import plan from uploaded statements: parse -> classify -> pair -> dedupe -> reconcile."""
import hashlib
import uuid
from collections import Counter, defaultdict
from datetime import datetime
from typing import Dict, List, Tuple

from .accounts import SET_ASIDE, Account, Accounts, File, apart, by_name_of_bank, label_key, place
from .categories import enrich, original_description, shop_types
from .classify import build_entries
from .layouts import Formats, look
from .models import Leg
from .own import ELSEWHERE, complete, owner, questions, who
from .lines import links, read_lines, separate_trades
from .readers import BY_NAME, READERS, find_reader, is_newest_first
from .readers.base import because, entry
from .table import NotReadable, refuse_other_files
from .trades import attach_gains, loss_category, merge_trades
from .typed import Typed, describe
from .util import decode_bytes, norm


def _d(iso):
    return datetime.strptime(iso[:10], "%Y-%m-%d")


def _consume(pool: Dict, key, day, tol, rid=None):
    """One-to-one match against a list of existing (day, id) within +-tol days: what was taken, or None.
    Among equally close ones, `rid` goes first."""
    days = pool.get(key)
    if not days:
        return None
    best = None
    for idx, (dd, stored) in enumerate(days):
        gap = (abs((day - dd).days), stored != rid)
        if gap[0] <= tol and (best is None or gap < best[0]):
            best = (gap, idx)
    return None if best is None else days.pop(best[1])


def mark_duplicates(entries: List[dict], existing: dict, typed: Typed = None) -> None:
    """Flag entries that are already in the dashboard data. Matches legacy imports too (see tests).
    `_stored` says with which movement each one was matched. `typed` are the stored ones that were added by hand."""
    if typed:
        existing = typed.others(existing)
    exact: Dict[Tuple, list] = defaultdict(list)
    loose: Dict[Tuple, List[tuple]] = defaultdict(list)
    trf: Dict[Tuple, List[tuple]] = defaultdict(list)
    for kind, field in (("expense", "expense"), ("income", "income")):
        for r in existing.get(kind + "s", []):
            # a negative expense is money that came back: in a statement it looks like any other incoming amount
            k = "income" if r["amount"] < 0 else kind
            text = original_description(r.get(field)).strip().lower()
            exact[(k, r.get("account", ""), r["date"][:10], round(abs(r["amount"]), 2), text)].append(r.get("id"))
            loose[(k, r.get("account", ""), round(abs(r["amount"]), 2))].append((_d(r["date"]), r.get("id")))
    for t in existing.get("transfers", []):
        trf[(t.get("from", ""), t.get("to", ""), round(t["amount"], 2))].append((_d(t["date"]), t.get("id")))

    pending = []
    for e in sorted(entries, key=lambda x: x["date"]):
        if e["kind"] == "transfer":
            found = e["from"] and e["to"] and _consume(trf, (e["from"], e["to"], e["amount"]), _d(e["date"]), 2)
            if found:
                e["status"], e["_stored"] = "duplicate", found[1]
            continue
        kind = "income" if e["kind"] == "refund" else e["kind"]
        k = (kind, e["account"], e["date"][:10], e["amount"], e["description"].strip().lower())
        if exact[k]:
            e["_stored"] = exact[k].pop(0)
            # keep the loose pool consistent
            _consume(loose, (kind, e["account"], e["amount"]), _d(e["date"]), 0, e["_stored"])
            e["status"] = "duplicate"
        else:
            pending.append((kind, e))
    # only once every exact match took its own record: otherwise one stored record could hide two bank rows
    if typed:
        typed.match(entries, 0)         # typed the same day: surer than an old record of the day before
    for kind, e in pending:
        if e["status"] != "new":
            continue
        found = _consume(loose, (kind, e["account"], e["amount"]), _d(e["date"]), 1)
        if found:
            e["status"], e["_stored"] = "duplicate", found[1]
            e["notes"].append("matched an existing record by account+amount+date (description differs) - untick 'skip' if this is a different purchase")
            e["dup_fuzzy"] = True
    if typed:
        typed.match(entries)
    _mark_half_known(entries, trf)


def mark_as_without_rules(entries: List[dict], existing: dict, typed: Typed = None) -> None:
    """A rule can say now that a row is something else than when it was stored. What you have is what you decided, so before calling it new
    it is also looked for as it would be without the rule."""
    left = [e for e in entries if e["status"] == "new" and e.get("_instead")]
    if not left:
        return
    left += [dict(e, _instead=e["_instead"]["_instead"], _of=e) for e in left if e["_instead"].get("_instead")]        # your rule, over what the reader works out on its own
    taken = {e["_stored"] for e in entries if e.get("_stored")}
    free = typed.others(existing) if typed else existing
    free = {s: [r for r in rows if not r.get("id") or r["id"] not in taken] if s in ("incomes", "expenses", "transfers") else rows for s, rows in free.items()}
    before = [dict(e["_instead"], why=e["why"]) for e in left]
    mark_duplicates(before, free)
    for e, b in zip(left, before):
        e = e.get("_of", e)
        if b["status"] == "duplicate" and e["status"] == "new":
            e.clear()
            e.update(b)


def _mark_half_known(entries: List[dict], trf: Dict[Tuple, List[tuple]]) -> None:
    """Second pass, after exact matches took theirs: one side of the transfer is unknown or only guessed, but a stored
    transfer has the same amount and date (+-2 days) on the side we do know. The stored one is what you decided."""
    for e in sorted(entries, key=lambda x: x["date"]):
        if e["status"] != "new":
            continue
        if e["kind"] == "transfer":
            src = e["from"] if e["from_conf"] == "certain" else None
            dst = e["to"] if e["to_conf"] == "certain" else None
            if bool(src) == bool(dst):
                continue
        elif e.get("_bank_transfer"):
            src, dst = (e["account"], None) if e["kind"] == "expense" else (None, e["account"])
        else:
            continue
        day = _d(e["date"])
        options = [(abs((day - d).days), key) for key, days in trf.items() for d, _ in days
                   if key[2] == e["amount"] and abs((day - d).days) <= 2 and (key[0] == src if src else key[1] == dst)]
        if not options:
            continue
        _, key = min(options)
        e.update({"status": "duplicate", "_stored": _consume(trf, key, day, 2)[1], "kind": "transfer", "account": None, "from": key[0], "to": key[1],
                  "conf": "certain", "needs_input": False, "notes": ["already stored as this transfer"]})


def recognise(entries: List[dict], where: List[list], lines: List[dict], seen: List[dict], existing: dict) -> Tuple[dict, list]:
    """Entries whose bank lines are already behind a stored movement: sure, whatever its text or category is now.
    `where` has the lines of each entry and `seen` what the storage knows of each line (Storage.seen_lines).
    Returns the stored data that is still free to match by amount and date, and the old records to replace."""
    records = {r["id"]: (s, r) for s in ("incomes", "expenses", "transfers") for r in existing.get(s, []) if r.get("id")}
    claimed, repairs = set(), []
    for e, mine in zip(entries, where):
        found = {i: seen[i]["movements"][part] for i, part in mine if part in seen[i]["movements"]}
        claimed.update(found.values())
        if not found:
            if any(part in seen[i]["removed"] for i, part in mine):
                e["status"], e["_sure"] = "duplicate", True
                e["notes"].append("you removed this movement - tick it if you want it back")
            elif all(seen[i]["repeated"] or seen[i]["empty"] for i, _ in mine):
                e["status"] = "duplicate"
                e["notes"].append("the bank repeats this row, with the same reference" if seen[mine[0][0]]["repeated"] else "a row without money, seen before")
            continue
        rid = next(iter(found.values()))
        section, rec = records.get(rid, (None, {}))
        sides = (rec.get("from"), rec.get("to"))
        missing = [lines[i]["bank"] for i, _ in mine if i not in found]
        if section == "transfers" and "" in sides and e["conf"] == "matched" and set(sides) - {""} <= {e["from"], e["to"]}:
            e["_sure"] = True               # it was waiting for the other bank, and here it is
            repairs.append({"entry_id": e["id"], "transfer_id": rid, "transfer": rec["transaction"], "date": rec["date"][:10], "amount": rec["amount"], "half": True, "account": rec["from"] or rec["to"]})
            continue
        if section and any(bank not in sides for bank in missing):
            # one statement was imported alone and this one tells the rest: never drop the new line in silence
            text = rec.get("transaction") or rec.get("income") or rec.get("expense")
            repairs.append({"entry_id": e["id"], "transfer_id": rid, "transfer": text, "date": rec["date"][:10], "amount": rec["amount"]})
            e["conf"], e["needs_input"], e["_sure"] = "needs_input", True, True
            e["notes"].append(f"half of this transfer is already stored in another way ({text}) - committing will replace it")
            continue
        e["_sure"] = True
        e["status"], e["needs_input"], e["_stored"] = "duplicate", False, rid if len(set(found.values())) == 1 else None
        if section == "transfers" and (e["kind"], e["from"], e["to"]) != ("transfer", *sides):
            e.update({"kind": "transfer", "account": None, "from": sides[0], "to": sides[1], "conf": "certain",
                      "notes": ["already stored as this transfer"]})
    free = {s: [r for r in rows if r.get("id") not in claimed] if s in ("incomes", "expenses", "transfers") else rows
            for s, rows in existing.items()}
    return free, repairs


def ask_about_doubts(entries: List[dict], where: List[list], lines: List[dict], seen: List[dict], tied: dict, existing: dict) -> None:
    """The bank gave one reference to two different rows: the reference cannot decide, so the user does. And a row that looks
    like a stored movement which came from ANOTHER row of the same bank may be a second, equal one: it is shown."""
    records = {r["id"]: (s, r) for s in ("incomes", "expenses", "transfers") for r in existing.get(s, []) if r.get("id")}
    for e, mine in zip(entries, where):
        if e.get("_stored") and not e.get("_sure") and not e.get("same_as") and {lines[i]["bank"] for i, _ in mine} & tied.get(e["_stored"], set()):
            e["dup_fuzzy"], e["same_as"] = True, describe(*records[e["_stored"]], typed=False)
            e["notes"].append("looks like a movement you already have, but that one came from another row of this bank - tick it if this is a second one")
        old = next((seen[i]["changed"] for i, _ in mine if seen[i]["changed"]), None)
        if not old or e.get("_sure"):
            continue
        e["notes"].append(f"the bank already used this row's reference for something different ({old['date']}, {old['amount']:.2f} €) - "
                          "check whether this is another movement or a correction of that one")
        if e["status"] == "new":
            e["conf"], e["needs_input"] = "needs_input", True
        else:
            e["dup_fuzzy"] = True       # shown among the ones to check


def find_repairs(entries: List[dict], existing: dict) -> List[dict]:
    """New income/expense that collides with an old transfer that has a missing account (e.g. 'Transferencia de X')."""
    repairs = []
    for e in entries:
        if e["status"] != "new" or e["kind"] not in ("income", "expense"):
            continue
        for t in existing.get("transfers", []):
            if (not t.get("from") or not t.get("to")) and abs(t["amount"] - e["amount"]) < 0.005 \
                    and abs((_d(t["date"]) - _d(e["date"])).days) <= 1 \
                    and e["account"] in (t.get("from"), t.get("to")):
                repairs.append({"entry_id": e["id"], "transfer_id": t.get("id"), "transfer": t.get("transaction"),
                                "date": t["date"][:10], "amount": t["amount"]})
                e["notes"].append("an old transfer with a missing account exists for this row - committing will retire it")
    return repairs


def _effect(e: dict) -> Dict[str, float]:
    if e["kind"] == "expense":
        return {e["account"]: -e["amount"]}
    if e["kind"] in ("income", "refund"):
        return {e["account"]: e["amount"]}
    out = defaultdict(float)
    if e["from"]:
        out[e["from"]] -= e["amount"]
    if e["to"]:
        out[e["to"]] += e["amount"]
    return out


def _last_rows(legs, readers) -> dict:
    """{account: the last row of its statements that says a balance}"""
    latest = {}
    for l in legs:
        if l.balance_after is None:
            continue
        cur = latest.get(l.source)
        # rows of the same moment: the last one of the file, or the first one if the bank lists the newest first
        if cur is None or l.date > cur.date or (l.date == cur.date and (l.row < cur.row if is_newest_first(l, readers[l.bank]) else l.row > cur.row)):
            latest[l.source] = l
    return latest


def reconcile(legs, entries, existing, rules, repairs=(), invested=None, readers=READERS) -> List[dict]:
    """Compare the bank's own closing balance with what the dashboard would show after the import.
    `invested`: {investment account: (cost of what you still own, date)}."""
    latest = _last_rows(legs, readers)
    delta = defaultdict(float)
    for e in entries:
        if e["status"] == "new":
            for acc, v in _effect(e).items():
                delta[acc] += v
    for r in repairs:  # retiring an old broken transfer removes its effect on the balances
        for t in existing.get("transfers", []):
            if t.get("id") == r["transfer_id"] and r["transfer_id"] or (
                    r["transfer_id"] is None and t.get("transaction") == r["transfer"] and t["date"][:10] == r["date"]
                    and abs(t["amount"] - r["amount"]) < 0.005 and (not t.get("from") or not t.get("to"))):
                if t.get("from"):
                    delta[t["from"]] += t["amount"]
                if t.get("to"):
                    delta[t["to"]] -= t["amount"]
                break
        for section, sign in (("incomes", -1), ("expenses", 1)):
            for t in existing.get(section, []):
                if r["transfer_id"] and t.get("id") == r["transfer_id"]:
                    delta[t["account"]] += sign * t["amount"]
    now = {a["account"]: a.get("balance") for a in existing.get("accounts", [])}
    fees = defaultdict(float)
    for l in legs:
        fees[l.source] += l.fee
    out = []
    for src, l in latest.items():
        dash = now.get(src)
        projected = None if dash is None else round(dash + delta[src], 2)
        out.append({"account": src, "bank_balance": l.balance_after, "bank_date": l.date[:10],
                    "dashboard_now": dash, "projected": projected,
                    "diff": None if projected is None else round(projected - l.balance_after, 2),
                    "statement_fees": round(fees[src], 2)})
    for wallet, (cost, date) in (invested or {}).items():       # no bank balance here: compare with the cost of what you still own
        if now.get(wallet) is None:
            continue
        projected = round(now[wallet] + delta[wallet], 2)
        out.append({"account": wallet, "basis": "cost", "bank_balance": cost, "bank_date": date,
                    "dashboard_now": now[wallet], "projected": projected, "diff": round(projected - cost, 2),
                    "statement_fees": 0.0})
    return out


def balance_check(plan, existing, starts) -> List[dict]:
    """The accounts whose first statement is this one: [{"account", "from", "date", "balance"}], with the balance that the bank says at the end, or None if the file
    does not have it. `starts` is Storage.starts(). The reconciliation of the accounts that started like that is corrected: the statement may be older than the others."""
    said = {r["account"]: r for r in plan["reconcile"] if not r.get("basis")}
    spans = defaultdict(list)
    for f in plan["files"]:
        if f.get("account") and f["from"] and f["file"] not in plan.get("unassigned", []):
            spans[f["account"]] += [f["from"], f["to"]]
    had = {(r["entry_id"], r["account"]) for r in plan["repairs"] if r.get("half")}         # that account already counted its half
    effects = [(e["date"][:10], {k: v for k, v in _effect(e).items() if (e["id"], k) not in had}) for e in plan["entries"] if e["status"] == "new"]
    for name, r in said.items():
        start = starts.get(name)
        if start and start["known"] and r["projected"] is not None:
            after = sum(sign * m["amount"] for section, sign, side in (("incomes", 1, "account"), ("expenses", -1, "account"), ("transfers", 1, "to"), ("transfers", -1, "from"))
                        for m in existing.get(section, []) if m.get(side) == name and m["date"][:10] > r["bank_date"])
            older = sum(effect.get(name, 0) for day, effect in effects if day < start["from"])
            r["projected"] = round(r["projected"] - after - older, 2)
            r["diff"] = round(r["projected"] - r["bank_balance"], 2)
    for p in plan.get("pots", []):                  # savings without a statement: how much there is can only be said by the user
        if starts.get(p["account"], False) is None:
            spans[p["account"]] += [p["from"], p["to"]]
    out = []
    for name, days in spans.items():
        start = starts.get(name, False)
        # a statement with nothing new says nothing, unless the balance is still to be said
        if start is None or (start and not start["known"]):
            r = said.get(name)
            out.append({"account": name, "from": min(days + ([start["from"]] if start else [])), "date": r["bank_date"] if r else max(days), "balance": r["bank_balance"] if r else None})
            if not r and name in plan.get("least", {}):         # it cannot have been below zero: there was at least this
                out[-1]["least"] = plan["least"][name]
            if r:
                r["first"] = True
    return out


def merge_legs(per_file: Dict[str, list]) -> list:
    """Two statements of the same account can overlap (e.g. 'last month' and 'last 3 months').
    A row present in several files is one transaction, not several; identical rows inside ONE file
    (two real purchases) are kept. We keep, per distinct row, the occurrence count of the file that has most."""
    key = lambda l: (l.source, l.date, round(l.amount, 2), l.description, l.balance_after, l.raw_type, l.counterparty_iban)
    counts = {f: Counter(key(l) for l in legs) for f, legs in per_file.items()}
    owner = {}
    for f, c in counts.items():
        for k, n in c.items():
            if k not in owner or n > counts[owner[k]][k]:
                owner[k] = f
    return [l for f, legs in per_file.items() for l in legs if owner[key(l)] == f]


def _invested(trades, positions) -> dict:
    """{investment account: (cost of what it holds, last trade seen)}, only of those whose purchases are all known."""
    out = {}
    for wallet in dict.fromkeys(wallet for wallet, _ in trades):
        held = [p for p in positions.values() if p["account"] in (None, wallet)]
        if all(p["complete"] for p in held):
            out[wallet] = (round(sum(p["cost"] for p in held), 2), max(t["date"] for w, t in trades if w == wallet)[:10])
    return out


def _give_accounts(found: List[File], accounts: Accounts, managed) -> List[dict]:
    """Write in each row the account it belongs to. Returns the ones that have to exist to save it (see Storage.save_analysis)."""
    needed, wallets = {}, {}
    for f in found:
        if not f.account:
            continue
        if f.how != "empty":
            needed[f.account] = accounts.spec(f.account)
        for leg in f.legs:
            leg.source = f.account
            if leg.wallet:
                if f.account not in wallets:
                    wallets[f.account] = accounts.wallet_of(f.account)
                    needed[wallets[f.account]] = accounts.spec(wallets[f.account], cash=f.account)
                leg.wallet = wallets[f.account]
                if managed and leg.extra.get("trade"):
                    leg.extra["trade"]["account"] = leg.wallet
    return list(needed.values())


def _file_info(f: File, managed) -> dict:
    first, last = f.dates
    info = {"file": f.name, "bank": f.account or f.reader.name, "rows": len(f.legs), "ignored": len(f.statement.ignored), "from": first, "to": last}
    if managed:
        info.update({"account": f.account, "format": f.reader.key, "how": f.how, "iban": f.statement.iban[-4:], **({"layout": f.layout} if f.layout else {}),
                     **({"of": f.of, "product": f.statement.product} if f.of else {}),
                     "options": [{"id": a.id, "account": a.name, "archived": a.archived} for a in f.options]})
        if f.statement.notes:
            info["notes"] = f.statement.notes
    return info


def _unknown(name, raw, formats) -> dict:
    """A file of a bank that nobody has taught yet, for "unknown" or for "errors" if there is nothing to teach."""
    try:
        found = look(raw)
        return {"file": name, "rows": found["count"], "like": formats.like(found["spec"]["header"])}
    except NotReadable as ex:
        return {"file": name, "error": str(ex)}


def _read(name, raw, formats) -> File:
    """The file, read by the reader of its bank. None if it is of no known one. ValueError if it is, and cannot be read."""
    text = decode_bytes(raw)
    reader = find_reader(text)
    if reader and formats is None and reader.name not in BY_NAME:       # Notion only knows accounts by their name
        reader = None
    if reader and (formats is None or reader.owns(text)):
        return File(name, reader, reader.parse(text, name))
    found = formats and formats.find(raw)
    return File(name, found.reader, found.reader.parse("", name), layout=found.layout) if found else None


def _aside(accounts: Accounts, readers, existing):
    """(entry) -> the other account of the same bank, for what the bank moves between its own (classify.build_entries)."""
    before = {}                                     # what you have already says which one it was, even if it has another name now
    for t in existing.get("transfers", []):
        for mine, other in ((t.get("from"), t.get("to")), (t.get("to"), t.get("from"))):
            if mine and other:
                before[(mine, original_description(t.get("transaction")))] = other

    def find(e):
        leg = e["_legs"][0]
        if leg.extra.get("product"):                # savings move money with the main account
            return accounts.main_of(readers[leg.bank]) if e["to_conf"] != "hint" and e["from_conf"] != "hint" else None
        if not e.get("_pot"):
            return None
        known = accounts.get(before.get((leg.source, leg.description)))
        if known and not known.archived and known.type not in ("checking", "cash"):
            return known.name
        mine, side = ("from", "to") if leg.amount < 0 else ("to", "from")           # its own statement came before, with another name
        there = {t[side] for t in existing.get("transfers", []) if t.get(side) and t.get(mine) in ("", None, leg.source) and abs(t["amount"] - e["amount"]) < 0.005
                 and abs((_d(t["date"]) - _d(e["date"])).days) <= 1 and (accounts.get(t[side]) or Account("")).type in SET_ASIDE and accounts.get(t[side]).reads(readers[leg.bank])}
        if len(there) == 1:
            accounts.same.setdefault((leg.bank, label_key(e["_pot"])), *there)
        return accounts.aside(readers[leg.bank], leg.source, e["_pot"])
    return find


def _against_statements(entries, legs, existing, accounts: Accounts) -> None:
    """What was taken for money between two accounts of the same bank, when the statement of the other one covers that day and does not have it: it is not
    with that account. Its balance would stop being the one of the bank."""
    days, stored = defaultdict(list), defaultdict(list)
    for leg in legs:
        days[leg.source].append(leg.date[:10])
    for section in ("incomes", "expenses"):
        for r in existing.get(section, []):
            if (accounts.get(r["account"]) or Account("", type="savings")).type not in SET_ASIDE:
                stored[r["account"]].append(r["date"][:10])
    spans = [{name: (min(d), max(d)) for name, d in found.items()} for found in (days, stored)]
    for e in entries:
        if e["status"] != "new" or e["kind"] != "transfer" or not e.get("_inside") or len(e["_legs"]) != 1 or e["conf"] == "matched":
            continue
        side = "to" if e["_dir"] == "out" else "from"
        if any(s[e[side]][0] < e["date"][:10] < s[e[side]][1] for s in spans if e[side] in s):
            if e.get("_else"):
                e.update({k: e["_else"][k] for k in ("kind", "account", "person", "ask", "from", "to", "from_conf", "to_conf")}, why=["The main account does not have this row: it is with somebody else."])
            else:
                e.update({side: None, side + "_conf": None, "why": [f"The statement of {e[side]} does not have it."]})


USUAL_INTEREST = 0.05               # of everything that was put in. More than that is money from before the first statement


def _never_below_zero(entries, legs, existing, accounts: Accounts, readers) -> Tuple[list, dict]:
    """Savings and funds without a statement give back more than what was put in them: the rest is their interest, that no file tells. If it is too much for that,
    there was money before the first day. Returns the entries of the interest and {account: the least that it can have at the end}."""
    said, sources = _last_rows(legs, readers), {leg.source for leg in legs}
    start = {a["account"]: a.get("initialAmount") or 0.0 for a in existing.get("accounts", [])}
    moves = defaultdict(list)
    for section, sign, side in (("incomes", 1, "account"), ("expenses", -1, "account"), ("transfers", 1, "to"), ("transfers", -1, "from")):
        for r in existing.get(section, []):
            moves[r.get(side)].append((r["date"][:10], sign * r["amount"], None))
    touched = set()
    for e in entries:
        if e["status"] == "new":
            for name, value in _effect(e).items():
                moves[name].append((e["date"][:10], value, e))
                touched.add(name)
    interest, least = [], {}
    for name in sorted(n for n in touched if n):
        account, last = accounts.get(name), said.get(name)
        if not account or account.type == "investment" or not (account.type in SET_ASIDE and readers.get(account.bank) and readers[account.bank].pot or name in sources and not last):
            continue
        day, now = (last.date[:10], last.balance_after) if last else ("", start.get(name, 0.0))
        put, more = max(now, 0.0), 0.0
        for date, value, e in sorted((m for m in moves[name] if m[0] > day), key=lambda m: (m[0], -m[1])):
            now, put = round(now + value, 2), put + max(value, 0.0)
            if now >= 0:
                continue
            if e and account.type in SET_ASIDE and -now <= put * USUAL_INTEREST:
                row = e["_legs"][0]
                label = name.rpartition(" - ")[2]
                leg = Leg(source=name, bank=row.bank, date=row.date, amount=-now, description=f"Interest - {label}", row=row.row, file=row.file, extra={"part": "result"})
                interest.append(because(entry("income", leg, account=name), "More money came back than what was put in, and no statement tells the interest."))
            else:
                more -= now
            now = 0.0
        if more:
            least[name] = now
    return interest, least


def _leave_open(entries) -> None:
    """A transfer of yours whose other bank is not here: it waits for it, and nobody has to say anything now (own.ELSEWHERE)."""
    for e in entries:
        if e["status"] == "new" and e.get("_yours") and e["kind"] in ("income", "expense"):
            side = "to" if e["kind"] == "income" else "from"
            e.update({"kind": "transfer", side: e["account"], side + "_conf": "certain", "account": None, "category": None, "ask": False})
        if e["status"] == "new" and e["kind"] == "transfer" and not e.get("trade") and bool(e["from"]) != bool(e["to"]) and not e.get("same_as"):
            e["to" if e["from"] else "from"] = ELSEWHERE
            e.update(conf="open", needs_input=False, notes=[n for n in e["notes"] if not n.startswith("pick the ")])


def build_plan(files: List[Tuple[str, bytes]], rules: dict, existing: dict, ledger: dict = None,
               seen_lines=None, accounts: Accounts = None, known_rows=None, chosen: dict = None,
               formats: Formats = None, said: dict = None) -> dict:
    """See _build. Somebody who has not said their name has it worked out: the same money that leaves one of their banks and reaches another is a transfer
    of theirs, unless they say no. Those are in plan["joined"], like the ones of plan["own"], and nobody has to answer."""
    said, known = said or {}, accounts and accounts.known
    make = lambda said: _build(files, rules, existing, ledger, seen_lines, accounts and Accounts(known), known_rows, chosen, formats, said)
    plan = make(said)
    joined = [] if rules.get("own_names") else plan.get("own", [])
    if not joined:
        return plan
    mine = owner(joined)                            # and with your name, everything else that you sent to yourself is yours too
    rules = dict(rules, own_names=mine) if mine else rules
    plan = make(dict(said, own=[*said.get("own", ()), *(i for q in joined for p in q["pairs"] for i in p["ids"])]))
    names = {norm(n) for q in joined for n in q["names"]}
    plan["joined"] = joined
    if names and "who" in plan:
        del plan["who"]                             # one of them is the user
    return plan


def _build(files: List[Tuple[str, bytes]], rules: dict, existing: dict, ledger: dict = None,
           seen_lines=None, accounts: Accounts = None, known_rows=None, chosen: dict = None,
           formats: Formats = None, said: dict = None) -> dict:
    """`seen_lines` (Storage.seen_lines) is only given by a storage that keeps the lines of the statements. Then the plan
    also has a private part, plan["statement"] (see ft/lines.py), that must never leave the server.
    `accounts` is only given by a storage that knows the bank of each one. Then a file can be of any of them, and the ones
    whose account is not clear are in plan["unassigned"]: their rows are not in the plan until the user says it.
    `formats` has the banks that the user taught (ft/layouts.py), and is only given by a storage that can keep them. Then the
    files of a bank that is not known are in plan["unknown"], waiting for the user to say what each column is.

    `said` is what the user answered in this review about whose money it is: {"own": ids of entries, "other": ids, "not_me": names, "nobody": bool}.
    What is still to be asked is in plan["own"] and plan["who"] (ft/own.py).

    In everything this returns, "bank" is the account of the statement, by its name."""
    ignored, errors, found, untaught = [], [], [], []
    readers, said = formats.all if formats else READERS, said or {}
    banks, window = {r.key: r.name for r in readers.values()}, int(rules.get("match_window_days", 3))
    managed = accounts is not None
    accounts = accounts or by_name_of_bank()
    for name, raw in files:
        try:
            refuse_other_files(raw)
            file = _read(name, raw, formats)
        except ValueError as ex:
            errors.append({"file": name, "error": str(ex)})
            continue
        if file:
            found.append(file)
        elif formats is None:
            *most, last = BY_NAME
            errors.append({"file": name, "error": f"Could not recognise this file (not an export of {', '.join(most)} or {last})."})
        else:
            new = _unknown(name, raw, formats)
            (errors if "error" in new else untaught).append(new)
    if managed:
        found = apart(found)
        place(found, accounts, rules.get("own_ibans", {}), existing, known_rows, chosen)
    else:
        for f in found:
            f.account, f.how = f.reader.name, "only"
    needed = _give_accounts(found, accounts, managed)
    for f in found:
        ignored.extend(f.statement.ignored)
    unassigned = [f.name for f in found if f.how == "ask"]
    file_info = [_file_info(f, managed) for f in found]
    foreign = Counter()
    for f in found:
        foreign.update(f.statement.foreign)
    placed = [i for f, i in zip(found, file_info) if f.how != "ask"]
    per_file = {f.name: f.legs for f in found if f.how != "ask"}
    legs = merge_legs(per_file)
    lines, where, known, free, replaced, pending, typed, asked, tied = [], [], [], existing, [], {}, None, {}, {}
    if seen_lines:
        lines = read_lines(legs, placed)
        known, tied = seen_lines(lines)
        pending = separate_trades(legs, lines, known, ledger or {})
    entries = build_entries(legs, rules, readers, said.get("own", ()), aside=_aside(accounts, readers, existing) if managed else None)
    pots = {}
    for e in entries if managed else ():            # savings that the main account talks about, whose statement may not be here
        for name in {e["from"], e["to"]} - {None}:
            account = accounts.get(name)
            if e["kind"] == "transfer" and account and account.type in SET_ASIDE and name not in {leg.source for leg in legs}:
                pots.setdefault(name, []).append(e["date"][:10])
    needed += [accounts.spec(name) for name in pots if name not in {n["account"] for n in needed}]
    seen = {l.extra["trade"]["id"]: l.extra["trade"] for l in legs if l.extra.get("trade")}
    entries, positions = attach_gains(entries, merge_trades(ledger or {}, seen), loss_category(existing.get("categories", [])))
    if seen_lines:
        where = links(entries, legs)
        free, replaced = recognise(entries, where, lines, known, existing)
        typed = Typed(existing, tied)
    unknown = [e for e in entries if e["status"] == "new" and not e.get("_sure")]
    mark_duplicates(unknown, free, typed)
    mark_as_without_rules(unknown, free, typed)
    if typed:
        replaced = replaced + typed.replaced(unknown)
        taken = {e["_stored"] for e in entries if e.get("_stored")} | {r["transfer_id"] for r in replaced}
        left = {s: [r for r in rows if r.get("id") not in taken] if s in ("incomes", "expenses", "transfers") else rows for s, rows in free.items()}
        halves = complete([e for e in entries if e["id"] not in {r["entry_id"] for r in replaced}], left, window, banks)
        replaced = replaced + halves
        left = {s: [r for r in rows if r.get("id") not in {h["transfer_id"] for h in halves}] if s in ("incomes", "expenses", "transfers") else rows
                for s, rows in left.items()}
        if managed:
            _against_statements(entries, legs, existing, accounts)
        asked = {"own": questions(entries, left, rules, window, banks, said), "who": who(entries, rules, said)}
    for e in entries:
        if e["status"] == "new" and (e.get("trade") or {}).get("role") == "sale" and e["trade"]["cost"] is None:
            e["conf"], e["needs_input"] = "needs_input", True
            e["notes"].append("purchases are missing, so the profit is unknown - add a "
                              f"{readers[e['_legs'][0].bank].name} export that "
                              "covers them, or type what these shares cost you")
    least = {}
    if managed and seen_lines:
        gone = {r["transfer_id"] for r in replaced}
        interest, least = _never_below_zero(entries, legs, {s: [r for r in rows if r.get("id") not in gone] if s in ("incomes", "expenses", "transfers") else rows
                                                            for s, rows in existing.items()}, accounts, readers)
        entries, where = entries + interest, where + links(interest, legs)
    # one that waits for its other bank has the row it comes from: another row of the same bank is another movement
    old = dict(existing, transfers=[t for t in existing.get("transfers", []) if t.get("id") not in tied]) if seen_lines else existing
    repairs = replaced + find_repairs([e for e in entries if not e.get("_sure")], old)
    types = dict(rules.get("_shop_types", {}), **shop_types(legs))
    enrich(entries, existing, rules.get("_learned_people", {}), types, sure=not managed)
    if managed:
        _leave_open(entries)
    if seen_lines:
        ask_about_doubts(entries, where, lines, known, tied, existing)
    invested = _invested([(leg.wallet, leg.extra["trade"]) for leg in legs if leg.extra.get("trade")], positions)
    recon = reconcile(legs, entries, existing, rules, repairs, invested, readers)

    learn = {}
    for e in entries:
        if e["kind"] == "transfer" and e["conf"] == "matched":
            for leg in e["_legs"]:
                iban = leg.counterparty_iban
                if iban and iban not in rules.get("own_ibans", {}):
                    other = e["from"] if leg.amount > 0 else e["to"]
                    learn[iban] = other
    if managed:
        for f in found:                 # the number of the account itself: next time it is enough
            iban = f.statement.iban
            if iban and f.account and iban not in rules.get("own_ibans", {}) and f.how not in ("ask", "empty"):
                learn[iban] = f.account
    statement = None
    if seen_lines:
        hashes = {name: hashlib.sha256(raw).hexdigest() for name, raw in files}
        statement = {"files": [{**{k: f[k] for k in ("file", "bank", "from", "to", "format") if k in f}, "sha256": hashes[f.get("of", f["file"])]} for f in placed],
                     "lines": lines, "trades": pending, "entries": {}}
        for e, mine in zip(entries, where):
            statement["entries"].setdefault(e["id"], []).append(
                {"lines": mine, "stored": e.get("_stored"), "fuzzy": bool(e.get("dup_fuzzy"))})
    for e in entries:
        e.pop("_legs", None)
        e.pop("_stored", None)
        e.pop("_sure", None)
        e.pop("_internal_only", None)
        e.pop("_dir", None)
        e.pop("_bank_transfer", None)
        e.pop("_anon", None)
        e.pop("_name", None)
        e.pop("_instead", None)
        e.pop("_against", None)
        e.pop("_auto", None)
        e.pop("_pot", None)
        e.pop("_else", None)
        e.pop("_yours", None)
        e.pop("_inside", None)
        if not managed:
            e.pop("why", None)
    entries.sort(key=lambda x: x["date"], reverse=True)
    new = [e for e in entries if e["status"] == "new"]
    return {
        "batch_id": uuid.uuid4().hex[:12],
        "files": file_info, "errors": errors,
        "entries": entries, "repairs": repairs, "reconcile": recon,
        "ignored": [vars(i) for i in ignored],
        "learn_ibans": learn,
        "trades": {tid: t for tid, t in seen.items() if tid not in pending},
        "shop_types": types,
        **({"statement": statement} if statement else {}),
        **({"unassigned": unassigned, "needed": needed} if managed else {}),
        **({"least": least} if least else {}),
        **({"unknown": untaught} if formats is not None else {}),
        **({"foreign": dict(foreign)} if foreign else {}),
        **({"pots": [{"account": name, "from": min(days), "to": max(days)} for name, days in pots.items()]} if pots else {}),
        **{k: v for k, v in asked.items() if v},
        "summary": {
            "total": len(entries), "new": len(new),
            "duplicates": sum(1 for e in entries if e["status"] == "duplicate"),
            "to_confirm": sum(1 for e in entries if e["status"] == "duplicate" and (e.get("same_as") or {}).get("typed")),
            "needs_input": sum(1 for e in new if e.get("needs_input")),
            "to_check": sum(1 for e in new if e["conf"] == "check"),
            "by_kind": {k: sum(1 for e in new if e["kind"] == k) for k in ("expense", "income", "refund", "transfer")},
        },
    }
