"""An invented person with six months of movements, to look around before adding anything.

It is written as the statements of three banks and goes in through the same door as the real ones, so every screen shows what it would show.
It lives in a database of its own, next to the real one and never inside it (SqliteStorage.start_example), and it always ends today."""
import random
from datetime import date, timedelta

from .accounts import Accounts
from .groups import starter
from .planner import build_plan
from .storage.base import ReviewedImport

NAME = "Alex Example"
MONTHS = 6

R_HEAD = "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
I_HEAD = "Concepto;Fecha;Importe;Saldo disponible\n"
T_HEAD = "datetime,date,account_type,category,type,asset_class,name,symbol,shares,price,amount,fee,tax,currency,original_amount,original_currency,fx_rate," \
         "description,transaction_id,counterparty_name,counterparty_iban,payment_reference,mcc_code\n"

# (shop, category, days between visits, from, to)
SHOPS = (("Green Basket Market", "Groceries", 4, 18, 62), ("Corner Bakery", "Groceries", 6, 3, 9), ("Blue Cup Coffee", "Coffee", 3, 2, 6),
         ("Noodle Garden", "Dining", 9, 14, 32), ("Tapas Lane", "Dining", 13, 18, 45), ("City Metro", "Transit", 8, 10, 20), ("Moonlight Cinema", "Going out", 19, 9, 24),
         ("Thread & Button", "Clothing", 24, 25, 80), ("Old Town Pharmacy", "Pharmacy", 27, 6, 22), ("Pixel Repair Shop", "Tech", 61, 35, 120))
FIXED = ((3, "Tunewave Music", "Subscriptions", 10.99), (12, "Streambox", "Subscriptions", 12.99), (6, "Iron Gym", "Gym", 34.90))
BILLS = ((2, "RENT MAPLE STREET 4", "Rent", (780, 780)), (9, "SUNPOWER ELECTRICITY", "Bills", (38, 71)), (15, "FASTLINE INTERNET", "Bills", (35, 35)))
BUDGETS = {"Groceries": 320.0, "Dining": 110.0, "Coffee": 40.0, "Transit": 45.0, "Rent": 780.0, "Bills": 110.0, "Clothing": 60.0}
UNKNOWN = "Market Square 21"            # one without a category, to see what the app does with it


def _months(today):
    first = date(today.year, today.month, 1)
    out = []
    for _ in range(MONTHS):
        out.insert(0, first)
        first = (first - timedelta(days=1)).replace(day=1)
    return out


def statements(today: date) -> list:
    """[(file name, contents)], as each bank would write them."""
    dice, months = random.Random(16), _months(today)
    price = lambda low, high: round(dice.uniform(low, high), 2)
    revolut, imagin, broker = [], [], []            # [(day, text, amount, kind of row)]
    for shop, _, every, low, high in SHOPS:
        day = months[0] + timedelta(days=dice.randrange(every))
        while day <= today:
            revolut.append((day, shop, -price(low, high), "Card Payment"))
            day += timedelta(days=max(1, every + dice.randint(-1, 1)))
    for n, month in enumerate(months):
        on = lambda day: month.replace(day=day)
        revolut += [(on(day), text, -amount, "Card Payment") for day, text, _, amount in FIXED]
        imagin += [(on(day), text, -price(*between), "") for day, text, _, between in BILLS]
        imagin += [(on(1), "NOMINA NORTHWIND STUDIO", 2150.0, ""), (on(4), "TRANSFERENCIA", -880.0, ""), (on(5), "TRANSFERENCIA", -300.0, "")]
        revolut.append((on(4), f"Transfer from {NAME}", 880.0, "Transfer"))
        broker.append((on(5), "TRANSFER_INSTANT_INBOUND", "", 0, 0, 300.0, f"Incoming transfer from {NAME}"))
        world, green = 98 + 1.7 * n + price(-1, 1), 41 + .6 * n + price(-1, 1)
        broker.append((on(7), "BUY", "World Index Fund", round(200 / world, 4), world, -200.0, "Buy trade"))
        if n % 2 == 0:
            broker.append((on(8), "BUY", "Clean Energy Fund", round(80 / green, 4), green, -80.0, "Buy trade"))
        broker.append((on(2), "INTEREST_PAYMENT", "", 0, 0, price(1, 2), "Interest payment"))
        if n % 3 == 2:
            broker.append((on(11), "DIVIDEND", "World Index Fund", 0, 0, price(4, 8), "Dividend"))
    trip = months[2]
    revolut += [(trip.replace(day=10), "Skyhop Airlines", -146.40, "Card Payment"), (trip.replace(day=20), "Thread & Button", 39.95, "Card Refund"),
                (max(months[-1], today - timedelta(days=3)), UNKNOWN, -23.40, "Card Payment"), (months[-2].replace(day=17), "Transfer from Sam Friend", 18.0, "Transfer")]

    for ago, rows, row in ((1, imagin, ("CASH MACHINE MAIN STREET", -20.0, "")), (2, broker, ("INTEREST_PAYMENT", "", 0, 0, .35, "Interest payment"))):
        rows.append((today - timedelta(days=ago), *row))            # every bank is up to date
    past = lambda rows: sorted((r for r in rows if r[0] <= today), key=lambda r: r[0])
    text, money = R_HEAD, 460.0
    for n, (day, what, amount, kind) in enumerate(past(revolut)):
        money = round(money + amount, 2)
        when = f"{day} {9 + n % 12:02d}:{n % 60:02d}:00"
        text += f"{kind},Current,{when},{when},{what},{amount:.2f},0.00,EUR,COMPLETED,{money:.2f}\n"
    files = [("example-revolut.csv", text)]
    rows, money = [], 1850.0
    euros = lambda v: f"{v:.2f}EUR".replace(".", ",")
    for day, what, amount, _ in past(imagin):
        money = round(money + amount, 2)
        rows.insert(0, f"{what};{day:%d/%m/%Y};{euros(amount)};{euros(money)}\n")
    files.append(("example-imagin.csv", I_HEAD + "".join(rows)))
    text = T_HEAD
    for n, (day, kind, name, shares, each, amount, what) in enumerate(past(broker)):
        trade = kind == "BUY"
        cells = [f"{day}T10:{n % 60:02d}:00Z", day, "DEFAULT", "TRADING" if trade else "CASH", kind, "FUND" if trade else "", name, name[:5].upper().strip() if name else "", shares or "",
                 f"{each:.2f}" if trade else "", f"{amount:.2f}", "", "", "EUR", "", "", "", what, f"example-{n}", NAME if "TRANSFER" in kind else "", "", "", ""]
        text += ",".join(str(c) for c in cells) + "\n"
    return [*files, ("example-trade-republic.csv", text)]


def fill(store, today: date) -> None:
    """Put it in an empty storage, as if somebody had answered the reviews."""
    store.save_you([NAME])
    first = starter()
    store.arrange([{"id": None, **g} for g in first["groups"]], [])
    files = [(name, text.encode()) for name, text in statements(today)]
    plan = build_plan(files, store.rules(), store.load(), store.trades(), store.seen_lines, Accounts(store.known_accounts()), store.known_rows)
    store.save_analysis(plan.pop("trades"), plan.pop("shop_types"), accounts=plan.pop("needed"))
    category = {"CASH MACHINE MAIN STREET": "Going out", **{shop: c for shop, c, *_ in SHOPS}, **{text: c for _, text, c, _ in FIXED + BILLS}, "Skyhop Airlines": "Flights"}
    units = {}
    for e in plan["entries"]:
        if e["kind"] in ("expense", "refund"):
            e["category"] = category.get(e["description"])
        if e["ask"]:
            e.update(kind="refund", category="Dining", note="dinner")
        units.setdefault(e.get("group") or e["id"], []).append(e)
    spans = {f["account"]: (f["from"], f["to"]) for f in plan["files"]}
    balances = {r["account"]: r["bank_balance"] for r in plan["reconcile"] if not r.get("basis")}
    balances["Trade Republic"] = 640.0 + round(sum(_cash(e) for e in plan["entries"]), 2)
    done = store.commit_import(ReviewedImport(plan=plan, units=list(units.values()), accounts=store.accounts(),
                                              balances={name: (balances[name], *spans[name]) for name in spans}))
    if done.failed:
        raise ValueError(done.failed[0]["error"])
    store.save_settings({"budgets": BUDGETS, "savings_target": 20})
    leisure = next(g for g in store.load_for_screens()["groups"] if g["group"] == "Leisure")
    store.save_group_budgets({leisure["id"]: 90.0})


def _cash(e):
    """What an entry leaves in the account of the broker."""
    broker = "Trade Republic"
    if e["kind"] == "transfer":
        return (e["to"] == broker) * e["amount"] - (e["from"] == broker) * e["amount"]
    return (e["account"] == broker) * (e["amount"] if e["kind"] == "income" else -e["amount"])
