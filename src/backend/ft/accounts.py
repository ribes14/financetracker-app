"""Which accounts there are, and to which one each statement belongs.

A bank does not say whose a file is, so it is worked out from what the file has, the surest first:

  iban        the account number written in the file is one of yours
  chosen      you said it in this review
  lines       the file has rows that were already imported into that account
  balance     the file starts or ends with exactly the money that the account had that day
  movements   several of its rows are already in that account, the same day, with the same amount and text
  only        there is a single account of that bank, and nothing in the file says that it is another one
  new         there is no account that could be: it is created
  ask         none of these: the review asks, and its rows wait for the answer. Nothing is guessed

A bank can have several accounts in one file: the main one, savings, a fund. Each one is a File of its own (`apart`), and the ones that are not
the main one never ask: there is one for them, or it is created with the name that the bank gives it ('Revolut - Savings').

A storage that only knows accounts by their name (Notion) has one per bank, the one with the name of the bank.
"""
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from .categories import original_description
from .lines import read_lines
from .readers import READERS, Reader, Statement, is_newest_first, wallet_name
from .util import norm

NOT_FOR_STATEMENTS = ("cash", "investment")         # money in your hand, and what an account holds: its statements are of the account that pays
SET_ASIDE = ("savings", "pocket")
FEW = 2                                             # one equal movement can be a coincidence


@dataclass
class Account:
    name: str
    id: Optional[str] = None                        # None = it does not exist yet
    type: str = "checking"
    bank: Optional[str] = None                      # key of the reader of its statements
    cash: Optional[str] = None                      # investment account: id of the account that pays
    archived: bool = False

    def reads(self, reader) -> bool:
        return self.bank == reader.key and self.type not in NOT_FOR_STATEMENTS

    @property
    def could_read(self) -> bool:
        """It has no bank yet, and could be the account of any."""
        return self.bank is None and self.type not in NOT_FOR_STATEMENTS and not self.archived


@dataclass
class File:
    name: str
    reader: Reader
    statement: Statement
    account: Optional[str] = None                   # name
    how: str = "ask"
    options: List[Account] = field(default_factory=list)        # the ones it could be, if you want to say it yourself
    layout: Optional[str] = None                    # id of the one that reads it, if its bank was taught by the user (ft/layouts.py)
    of: Optional[str] = None                        # name of the real file, if this is only one of the accounts that are in it

    @property
    def legs(self):
        return self.statement.legs

    @property
    def dates(self):
        days = sorted(leg.date[:10] for leg in self.legs)
        return (days[0], days[-1]) if days else (None, None)


# The money market fund of Revolut, with every name that it has had. There is one for each person
_FUND = re.compile(r"\b(?:[fm]mf|savings vault|money market|flexible (?:cash|account)|cash funds?|(?:fondos?|cuentas?) (?:monetarios?|flexibles?))\b|^(?:.* - )?liquidez$", re.I)


def label_key(name):
    """'EUR Savings account' and 'Savings' are the same thing, and so is a fund that the bank calls in another way now."""
    if _FUND.search(name):
        return "fund"
    return norm(re.sub(r"\b(?:accounts?|cuentas?|remuneradas?|eur|my|mi)\b", " ", name, flags=re.I)) or norm(name)


def apart(files: List["File"]) -> List["File"]:
    """The accounts that are together in a file, each one as a file of its own."""
    out = []
    for f in files:
        parts, st = [p for p in f.statement.parts if p.legs], f.statement
        if parts:
            st.ignored = [i for i in st.ignored if not i.reason.startswith("product ")]
        if st.legs or not parts:
            out.append(f)
        for p in parts:
            name = f"{f.name} ({p.product})"
            for leg in p.legs:
                leg.file = name
            out.append(File(name, f.reader, p, of=f.name))
        if parts and not st.legs:
            parts[0].ignored = st.ignored
    return out


def _same(name):
    return " ".join(name.split()).casefold()


class Accounts:
    def __init__(self, known: List[Account]):
        self.known = list(known)
        self.new: List[Account] = []
        self.same: Dict[tuple, str] = {}            # {(bank, name that it gives to savings): account}
        self.latest: Dict[tuple, str] = {}          # {(bank, label_key): the last name that the bank gave it}

    def get(self, name) -> Optional[Account]:
        return next((a for a in self.known + self.new if a.name == name), None)

    def free_name(self, name) -> str:
        taken, n = {_same(a.name) for a in self.known + self.new}, 1
        while _same(name if n == 1 else f"{name} {n}") in taken:
            n += 1
        return name if n == 1 else f"{name} {n}"

    def create(self, name, **kw) -> Account:
        self.new.append(Account(self.free_name(name), **kw))
        return self.new[-1]

    def wallet_of(self, name) -> str:
        """The investment account that this one pays. If there is none yet, the one that will be created."""
        account = self.get(name)
        linked = sorted((a for a in self.known if a.type == "investment" and a.cash and a.cash == account.id), key=lambda a: a.archived)
        if linked:
            return linked[0].name
        waiting = self.get(wallet_name(name))       # created by hand before the account that pays, with the name the app would give it
        if waiting and waiting.type == "investment" and not waiting.cash:
            return waiting.name
        return self.create(wallet_name(name), type="investment").name

    def main_of(self, reader) -> Optional[str]:
        """The account of this bank that is not savings nor a fund, if there is only one."""
        found = [a.name for a in self.known + self.new if a.reads(reader) and a.type not in SET_ASIDE and not a.archived]
        return found[0] if len(found) == 1 else None

    def aside(self, reader, owner, label) -> str:
        """The savings, pocket or fund `label` of the account `owner`. If there is none, it is created."""
        key = (reader.key, label_key(label))
        if key in self.same:
            return self.same[key]
        mine = [a for a in self.known + self.new if a.reads(reader) and a.type in SET_ASIDE]
        found = [a for a in mine if label_key(a.name.removeprefix(f"{owner} - ")) == key[1]]
        alone = [a for a in mine if not a.archived]
        if not found and len(alone) == 1 and " - " not in alone[0].name:        # one that the user made, with a name of theirs
            found = alone
        label = self.latest.get(key, label)
        name = found[0].name if found else self.create(f"{owner} - {label[:1].upper()}{label[1:40]}", type="savings", bank=reader.key).name
        self.same[key] = name
        return name

    def spec(self, name, cash=None) -> dict:
        """What a storage needs to have this account ready (Storage.save_analysis)."""
        a = self.get(name)
        return {"account": a.name, "type": a.type, "bank": a.bank, "cash": cash}


# ---------------------------------------------------------------- what the file says
def _strong_keys(f: File) -> set:
    """Keys of the rows that cannot be the same in two accounts: the bank's own reference, or a content with its balance."""
    found = read_lines(f.legs, [{"file": f.name}])
    strong = [line for line in found if line["key"].startswith("ref:") or line["balance"] is not None]
    return {line["key"] for line in strong} | {line["raw"] for line in strong if "raw" in line}


def _known_keys(f: File) -> list:
    """The ones to look for in what is stored. With '?', the rows that could be the same in two accounts as they are read now: they
    count if the stored one could not (Storage.known_rows)."""
    strong = _strong_keys(f)
    return sorted(strong | {f"?{line['raw']}" for line in read_lines(f.legs, [{"file": f.name}]) if "raw" in line and line["raw"] not in strong})


def _ends(f: File):
    """[(day, balance)] just before the first day of the file, and at the end of the last one."""
    legs = [leg for leg in f.legs if leg.balance_after is not None]
    if not legs or len(legs) < len(f.legs):
        return []
    legs.sort(key=lambda leg: (leg.date, -leg.row if is_newest_first(leg, f.reader) else leg.row))
    first, last = legs[0], legs[-1]
    before = datetime.strptime(first.date[:10], "%Y-%m-%d") - timedelta(days=1)
    return [(f"{before:%Y-%m-%d}", round(first.balance_after - first.amount + first.fee, 2)), (last.date[:10], round(last.balance_after, 2))]


def _balance_on(existing, name, day) -> Optional[float]:
    account = next((a for a in existing.get("accounts", []) if a["account"] == name), None)
    if not account or account.get("initialAmount") is None:
        return None
    total = account["initialAmount"]
    for section, sign, side in (("incomes", 1, "account"), ("expenses", -1, "account"), ("transfers", 1, "to"), ("transfers", -1, "from")):
        total += sum(sign * r["amount"] for r in existing.get(section, []) if r.get(side) == name and r["date"][:10] <= day)
    return round(total, 2)


def _movements_in(existing, name) -> Counter:
    out = Counter()
    for section, field_, sign in (("incomes", "income", 1), ("expenses", "expense", -1)):
        out.update((r["date"][:10], round(sign * r["amount"], 2), original_description(r.get(field_)).strip().lower())
                   for r in existing.get(section, []) if r.get("account") == name)
    for side, sign in (("to", 1), ("from", -1)):
        out.update((r["date"][:10], round(sign * r["amount"], 2), original_description(r.get("transaction")).strip().lower())
                   for r in existing.get("transfers", []) if r.get(side) == name)
    return out


def _alone(found: Dict[str, float]) -> Optional[str]:
    """The only one that has something, if there is only one."""
    some = [name for name, n in found.items() if n]
    return some[0] if len(some) == 1 else None


def _clash(a: File, b: File) -> bool:
    """Both files tell the same days, and tell different things: they are of two accounts. The first and last days do not
    count, because a file can be cut in the middle of them."""
    (a0, a1), (b0, b1) = a.dates, b.dates
    if a.statement.iban and b.statement.iban:
        return a.statement.iban != b.statement.iban
    if not a0 or not b0:
        return False
    inside = lambda f: {(leg.date, leg.amount, leg.description, leg.balance_after) for leg in f.legs if max(a0, b0) < leg.date[:10] < min(a1, b1)}
    one, two = inside(a), inside(b)
    return bool(one and two) and not one & two


# ---------------------------------------------------------------- the decision
def place(files: List[File], accounts: Accounts, own_ibans: dict, existing: dict, known_rows=None, chosen: dict = None) -> None:
    """Give each file its account. `own_ibans`: {IBAN: account}. `known_rows` is Storage.known_rows and `chosen` is
    {file name: account id}, what the user said in this review."""
    ibans = {"".join(k.split()).upper(): v for k, v in own_ibans.items()}
    numbers = defaultdict(set)
    for iban, name in ibans.items():
        numbers[name].add(iban)
    for leg, f in sorted(((leg, f) for f in files if f.reader.pot for leg in f.legs), key=lambda x: x[0].date):
        label = f.reader.pot(leg)
        if label:
            accounts.latest[(f.reader.key, label_key(label))] = label
    parts, files = [f for f in files if f.of], [f for f in files if not f.of]
    for f in files:
        _place(f, accounts, ibans, numbers, existing, known_rows, (chosen or {}).get(f.name))
    sure = ("iban", "chosen", "lines", "balance", "movements")
    for f in files:                                 # the same rows as another file whose account is known
        if f.how in ("ask", "only"):
            mine = _strong_keys(f)
            twin = _alone(Counter(g.account for g in files if g.how in sure and g.reader.key == f.reader.key and mine & _strong_keys(g)))
            if twin and accounts.get(twin) in f.options:
                f.account, f.how = twin, "lines"
    for n, f in enumerate(files):                   # two files that cannot be of the same account
        rivals = [g for g in files if g is not f and g.account == f.account and g.how != "ask" and f.legs and g.legs and _clash(f, g)]
        if f.how == "only" and rivals:
            f.account, f.how = None, "ask"
            for g in rivals:
                if g.how == "only":
                    g.account, g.how = None, "ask"
        elif f.how == "new" and any(files.index(g) < n for g in rivals):
            f.account, f.how = None, "ask"
    for f in parts:
        _place_part(f, [g for g in files if g.reader.key == f.reader.key], accounts, existing, known_rows)


def _place_part(f: File, mains: List[File], accounts: Accounts, existing, known_rows):
    owner = next((g.account for g in mains if g.name == f.of and g.account), None) or accounts.main_of(f.reader) or f.reader.name
    names, times = Counter(), Counter()             # what the main account calls it: 'To EUR Holidays' that day, and the same money here
    day = lambda leg: datetime.strptime(leg.date[:10], "%Y-%m-%d")
    here = defaultdict(list)
    for leg in f.legs:
        here[round(leg.amount, 2)].append((day(leg), leg.description))
    first, last = f.dates
    for g in mains:
        for leg in g.legs:
            label = f.reader.pot(leg)
            if not label or not first <= leg.date[:10] <= last:
                continue
            times[label] += 1
            there = here[round(-leg.amount, 2)]
            near = [x for x in there if abs((day(leg) - x[0]).days) <= 1]
            if near:                                # each row once, better the one with the same text
                there.remove(next((x for x in near if x[1] == leg.description), near[0]))
                names[label] += 1
    names = Counter({label: n for label, n in names.items() if 2 * n > times[label]})      # a few equal amounts are a coincidence
    mine = [a for a in accounts.known if a.reads(f.reader) and a.type in SET_ASIDE and not a.archived]
    rows = known_rows(_known_keys(f), *f.dates) if known_rows and mine else {}
    ends = [(d, value) for d, value in _ends(f) if value]
    known = _alone({a.name: rows.get(a.name, (0, 0))[0] for a in mine}) or _alone({a.name: any(_balance_on(existing, a.name, d) == v for d, v in ends) for a in mine})
    known = known or _told_before(f, mine, existing)
    kinds = {label_key(n) for n in names}
    f.account = known or accounts.aside(f.reader, owner, names.most_common(1)[0][0] if len(kinds) == 1 else f.statement.product)
    f.how = "lines" if known else "new" if any(a.name == f.account for a in accounts.new) else "only"
    for n in [*names, f.statement.product]:         # and those names are this account from now on
        accounts.same.setdefault((f.reader.key, label_key(n)), f.account)


def _told_before(f: File, mine: List[Account], existing) -> Optional[str]:
    """The main account came first: the savings that it already moved this same money with."""
    rows, times = Counter((leg.date[:10], round(leg.amount, 2), leg.description) for leg in f.legs), {}
    for a in mine:
        told = Counter()
        for t in existing.get("transfers", []):
            if a.name in (t.get("from"), t.get("to")):
                told[(t["date"][:10], round(t["amount"] if t.get("to") == a.name else -t["amount"], 2), original_description(t.get("transaction")))] += 1
        times[a.name] = sum((rows & told).values())
    best = max(times, key=times.get, default=None)
    return best if best and times[best] and list(times.values()).count(times[best]) == 1 else None


def _place(f: File, accounts: Accounts, ibans, numbers, existing, known_rows, chosen):
    st = f.statement
    mine = [a for a in accounts.known if a.reads(f.reader)]
    active = [a for a in mine if not a.archived]
    bankless = [a for a in accounts.known if a.could_read]
    f.options = active + bankless + [a for a in mine if a.archived]
    pick = next((a for a in f.options if chosen and a.id == chosen), None)
    settle = lambda account, how: (setattr(f, "account", account.name), setattr(f, "how", how))
    pool = active or [a for a in mine if a.archived]

    said = accounts.get(ibans.get(st.iban)) if st.iban else None
    if said and said in f.options:
        f.options = []                              # nothing to choose: to change it, change the IBAN of the account
        return settle(said, "iban")
    if pick:
        return settle(pick, "chosen")
    if not st.legs:                                 # nothing to import, so nothing to ask either
        f.how = "empty"
        if len(pool) == 1:
            f.account = pool[0].name
        return None

    others = [a for a in f.options if st.iban and numbers[a.name]]              # they have an IBAN, and it is not this one
    could = [a for a in f.options if a not in others and (a in pool or a in bankless)]
    rows = known_rows(_known_keys(f), *f.dates) if known_rows and could else {}
    ends = [(day, value) for day, value in _ends(f) if value]
    text = lambda leg: (leg.date[:10], round(leg.amount, 2), leg.description.strip().lower())

    def moves(name):
        n = sum((_movements_in(existing, name) & Counter(text(leg) for leg in f.legs)).values())
        return n if n >= FEW else 0
    for how, measure in (("lines", lambda a: rows.get(a, (0, 0))[0]), ("balance", lambda a: any(_balance_on(existing, a, day) == v for day, v in ends)),
                         ("movements", moves)):
        found = _alone({a.name: measure(a.name) for a in could})
        if found:
            return settle(accounts.get(found), how)

    if st.main:
        pool = [a for a in pool if a.type not in SET_ASIDE]
    denied = any(rows.get(a.name, (0, 0))[1] for a in pool)         # those days are already stored there, with other rows
    if len(pool) == 1 and not others and not denied:
        return settle(pool[0], "only")
    if not pool and not bankless and not others:
        made = next((a for a in accounts.new if a.bank == f.reader.key), None)
        return settle(made or accounts.create(f.reader.name, bank=f.reader.key), "new")
    f.how = "ask"
    return None


def by_name_of_bank() -> Accounts:
    """For a storage that does not know the type or the bank of its accounts."""
    known = []
    for r in READERS.values():
        known.append(Account(r.name, id=r.name, bank=r.key))
        if r.trades:
            known.append(Account(wallet_name(r.name), id=wallet_name(r.name), type="investment", cash=r.name))
    return Accounts(known)
