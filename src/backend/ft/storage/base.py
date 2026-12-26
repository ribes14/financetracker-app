"""What the app asks from its storage, whatever is behind (Notion and JSON files, or a SQLite database).

Words used here, all from the app:

  data      {"incomes", "expenses", "transfers", "categories", "accounts"}: lists of records, as the screens use them
  section   the first three of those names
  entry     a movement as the planner describes it: kind (expense / income / refund / transfer), description, note,
            amount, date, account or from/to, category... Accounts and categories go by name
  action    one line of the history, with the steps that take it back (see ft/journal.py)
  id        whatever the storage uses to recognise something. The app only hands it back, never builds one

Rules for every implementation:

* Each method that writes is ONE operation. A database must save all of it or nothing, in one transaction. A storage
  that cannot (Notion) must never leave half a unit behind without saying so.
* With `simulate=True` the same code runs, with the same checks and the same errors, but nothing is saved.
* The storage makes no safety copies. The app makes one before calling, and does not call if the copy fails.
* The app holds its data lock from reading until writing, so what was checked is still true when it is saved.
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Iterable, List, Optional, Tuple


NOT_MANAGED = "this storage cannot add or remove anything by hand"


class StorageError(RuntimeError):
    """The operation could not be done and nothing was changed. The message is for the user."""


class NotReady(StorageError):
    """The storage is not configured, so it cannot write."""


class HalfDone(StorageError):
    """The operation failed and something was left behind: the message says what to fix by hand."""


class Refused(StorageError):
    """What the user asks makes no sense with what is stored now. The message says why, and what to do instead."""


class NeedsConfirmation(StorageError):
    """It can be done, but it does more than it seems. Ask the user, and call again with `sure=True`."""


class UndoIncomplete(StorageError):
    """Some steps were taken back and `left` were not. Undoing the same action again continues from there."""

    def __init__(self, left: int, cause):
        super().__init__(str(cause))
        self.left = left


@dataclass
class Request:
    """A form that the user sent. The same one can arrive twice: a double tap, or a retry because the answer was lost."""
    id: str
    digest: str                 # of what it asks for: the same id with something else in it is not a retry


@dataclass
class ReviewedImport:
    """A statement import, as the user decided it."""
    plan: dict                  # the whole reviewed batch: also rows that are not imported, files and learned IBANs
    units: List[List[dict]]     # the entries to save. A unit goes in whole or not at all (a sale and its profit)
    accounts: dict              # what `accounts()` answered when the entries were checked
    retire_for: set = field(default_factory=set)        # entry ids whose old, incomplete transfer (plan["repairs"]) goes away
    costs: dict = field(default_factory=dict)           # {trade id: purchase cost typed by the user}
    people: List[Tuple[str, str, str]] = field(default_factory=list)    # (entry id, person, "income" | "refund") to remember
    hints: List[Tuple[str, dict]] = field(default_factory=list)         # (entry id, transfer hint) to remember
    balances: dict = field(default_factory=dict)        # {account: (balance at the end of its first statement or None if nobody knows, first day, last day)}


@dataclass
class Result:
    steps: list = field(default_factory=list)       # what changed, in the format of the history
    action_id: Optional[str] = None                 # None if nothing went into the history
    record: Optional[dict] = None                   # the edited movement, as it is now
    saved: list = field(default_factory=list)       # import: entry ids that went in
    failed: list = field(default_factory=list)      # import: [{id, description, error}]
    retired: list = field(default_factory=list)     # import: [{id, retired}] or [{id, error}]


class Storage(ABC):
    notice: Optional[str] = None        # something about where the data is that the user has to know

    # ------------------------------------------------------------ state
    @property
    def outside(self) -> bool:
        """Do the movements live outside the app, which only has a copy to refresh? The texts for the user depend on it."""
        return False

    @property
    @abstractmethod
    def can_sync(self) -> bool:
        """Is there an outside source to refresh from?"""

    @abstractmethod
    def check_ready(self) -> None:
        """Raise NotReady if it cannot write movements."""

    @property
    def can_replace(self) -> bool:
        """May a file of the user take the place of what is stored? Not if that loses the only copy of something."""
        return True

    @property
    def keeps_lines(self) -> bool:
        """Does it keep the lines of the statements? If not, the app never puts them in a review."""
        return False

    @property
    def can_manage(self) -> bool:
        """Can movements, categories and accounts be added and removed from the app? Only if this is where they live."""
        return False

    def seen_lines(self, lines: List[dict]) -> Tuple[List[dict], dict]:
        """What is known of each line of some statements (see ft/lines.py), in the same order:
        {"key": the one it has or would have, "movements": {part: id of the stored movement that comes from it}, "changed": {date, amount} of a different
        line with the same bank reference or None, "repeated": the same line comes earlier in the list,
        "empty": stored, but there was no money in it, "removed": parts whose movement the user removed by hand}. And {movement id: banks it already has a line from}.
        Only asked if `keeps_lines`."""
        raise NotImplementedError

    # ------------------------------------------------------------ reading
    @abstractmethod
    def load(self) -> dict:
        """All the data. A new copy: changing it changes nothing stored."""

    @abstractmethod
    def load_for_screens(self) -> dict:
        """The same, always with `last_synced`: a text, or None if there is no data yet or it does not come from outside."""

    @abstractmethod
    def accounts(self) -> dict:
        """{name: id} of the accounts that a new movement can use right now."""

    def known_accounts(self) -> Optional[list]:
        """Every account (ft.accounts.Account), archived ones included. None if it only knows them by their name: then each
        bank has one, with the name of the bank."""
        return None

    def known_rows(self, keys: List[str], first: str, last: str) -> dict:
        """{account: (how many of these lines it has from an import in force, how many lines of any kind between those days)}.
        A key that starts by '?' is the "raw" of a line (ft/lines.py) that only counts if the stored one has its balance or a reference.
        Only asked if `keeps_lines`."""
        raise NotImplementedError

    @abstractmethod
    def rules(self) -> dict:
        """Import rules, with what was learned from earlier imports."""

    @abstractmethod
    def trades(self) -> dict:
        """{trade id: trade}: every purchase and sale seen."""

    @abstractmethod
    def history(self) -> list:
        """Every action, oldest first."""

    @abstractmethod
    def settings(self) -> dict:
        """Budgets and savings goal."""

    @abstractmethod
    def covered(self) -> dict:
        """{account: last day imported from its statements}."""

    def export(self) -> dict:
        """Everything that is stored, to take it away (see ft/export.py): {"schema": version, "tables": {name:
        {"columns", "rows"}}, "balances": {account id: cents}, "rules": the file of the user or None}, with archived rows and the lines of the statements. Only for a storage that is the only owner of the data."""
        raise StorageError("your data is not kept in this app, so there is nothing to export from here")

    # ------------------------------------------------------------ the banks that the user teaches (ft/layouts.py)
    def formats(self) -> Optional[list]:
        """[{"key", "name", "removed", "layouts": [{"id", "spec"}]}], removed ones included. None if it cannot keep them."""
        return None

    def save_format(self, name: str, signature: str, spec: dict, key: Optional[str] = None, layout: Optional[str] = None) -> str:
        """Keep how a file is read, and return the key of its format. With `key` it is one more layout of a format that exists, with
        `layout` it takes the place of that one, and without them it is a new format. The same structure is never kept twice, so
        saving again is safe. Nothing that was imported changes."""
        raise StorageError(NOT_MANAGED)

    def rename_format(self, key: str, name: str) -> None:
        raise StorageError(NOT_MANAGED)

    def archive_format(self, key: str, archived: bool) -> None:
        """Stop using a format, or bring it back. Its accounts and what was imported stay as they are."""
        raise StorageError(NOT_MANAGED)

    # ------------------------------------------------------------ rules, people and answers. Only if `can_manage`. All of them go in the history
    def rules_for_screens(self) -> dict:
        """Everything that decides what a row of a statement is, to be seen and changed."""
        raise StorageError(NOT_MANAGED)

    def preview_rule(self, rule_id: Optional[str], fields: dict) -> dict:
        """The stored movements that a rule fits, and what it would say of each one. Nothing changes."""
        raise StorageError(NOT_MANAGED)

    def save_rule(self, rule_id: Optional[str], fields: dict, request: Optional[Request] = None, fill=False, simulate=False) -> Result:
        """Create it (without id) or change it. `fields`: text, match, result, and the ids `account`, `category` and `to`. With `fill`, the stored
        spending without a category that it fits gets the one of the rule, in the same action."""
        raise StorageError(NOT_MANAGED)

    def switch_rule(self, rule_id: str, enabled: bool, request: Optional[Request] = None, simulate=False) -> Result:
        raise StorageError(NOT_MANAGED)

    def remove_rule(self, rule_id: str, request: Optional[Request] = None, simulate=False) -> Result:
        """Also an answer that the app was told to remember."""
        raise StorageError(NOT_MANAGED)

    def order_rules(self, ids: List[str], request: Optional[Request] = None, simulate=False) -> Result:
        """`ids`: all the rules written in the app, the first to look at first."""
        raise StorageError(NOT_MANAGED)

    def save_you(self, names: List[str], days: Optional[int] = None, fees: Optional[bool] = None, request: Optional[Request] = None, simulate=False) -> Result:
        """How the banks write the name of the user, the days between the halves of a transfer, and whether Revolut fees are spending."""
        raise StorageError(NOT_MANAGED)

    def save_person(self, person_id: Optional[str], label: str, names: List[str], answer: Optional[str], request: Optional[Request] = None, simulate=False) -> Result:
        raise StorageError(NOT_MANAGED)

    def remove_person(self, person_id: str, request: Optional[Request] = None, simulate=False) -> Result:
        raise StorageError(NOT_MANAGED)

    def rules_file(self, what: str) -> Result:
        """"read": add what an old rules.json has and is not here. "ignore": go on without it."""
        raise StorageError(NOT_MANAGED)

    # ------------------------------------------------------------ writing outside the history
    @abstractmethod
    def sync(self, before_save: Callable[[], None]) -> dict:
        """Refresh the data from the outside source and return it. `before_save` runs once everything was read and
        before anything is saved; if it raises, nothing changes."""

    @abstractmethod
    def replace_sections(self, sections: Iterable[Tuple[str, list]]) -> dict:
        """Put these lists in place of the stored ones and return all the data."""

    @abstractmethod
    def save_analysis(self, trades: dict, shop_types: dict, accounts: Iterable[dict] = ()) -> List[str]:
        """Remember the trades and the kinds of shop seen in some statements, even if they are never imported.
        A purchase cost that the user typed is kept. `accounts` ({"account", "type", "bank", "cash"}) are the ones that the statements
        need: a storage with `known_accounts` creates the missing ones, and returns their ids."""

    def forget_accounts(self, ids: List[str]) -> None:
        """Take back accounts that `save_analysis` created and nothing uses."""

    @abstractmethod
    def mark_covered(self, files: list, statement: Optional[dict] = None) -> None:
        """Remember up to which day these statements ({bank, to}) reach. Never goes back. `statement` has their lines,
        when nothing in them was new and the storage keeps lines."""

    @abstractmethod
    def save_settings(self, settings: dict) -> None:
        """Replace the settings."""

    @abstractmethod
    def categorize(self, pairs: List[Tuple[str, str]], simulate=False) -> Result:
        """Give each expense its category: (expense id, category id). Not recorded in the history."""

    # ------------------------------------------------------------ operations that can be undone
    @abstractmethod
    def commit_import(self, reviewed: ReviewedImport, simulate=False) -> Result:
        """Save the units, retire old transfers and remember costs, answers and covered days. What did not go in is in
        `failed`, never lost in silence. Only what went in is remembered, and days are covered only if nothing failed."""

    @abstractmethod
    def confirm_income(self, income_id: str, simulate=False) -> Result:
        """The user says that this is real income: do not ask again."""

    @abstractmethod
    def replace_income(self, income_id: str, entry: dict, simulate=False) -> Result:
        """Archive a stored income and save this entry (money back) in its place."""

    @abstractmethod
    def edit(self, section: str, movement_id: str, fields: dict, simulate=False) -> Result:
        """Change `text` (description and note together, see categories.split_note) and/or `category` (a name)."""

    # ------------------------------------------------------------ by hand. Only if `can_manage`. All of them go in the history
    # A `request` that was already saved must be asked first with `already_done`, and saved with its change.
    def already_done(self, request: Request) -> Optional[Result]:
        """What this same request did the first time, or None. Refused if it said something else then."""
        return None

    def add(self, entry: dict, request: Optional[Request] = None, simulate=False) -> Result:
        """A new movement. Its account and category have to exist. Its record has "typed"."""
        raise StorageError(NOT_MANAGED)

    def remove(self, section: str, movement_id: str, request: Optional[Request] = None, sure=False, simulate=False) -> Result:
        """Archive a movement, together with what cannot stay without it (its fees). Refused for investments."""
        raise StorageError(NOT_MANAGED)

    def complete_transfer(self, movement_id: str, account_id: str, request: Optional[Request] = None, simulate=False) -> Result:
        """The other account of a transfer that was saved with only one, because its bank was not here yet."""
        raise StorageError(NOT_MANAGED)

    def place_transfers(self, ids: list, account_id: Optional[str], name: str = "", value: Optional[float] = None, day: str = "",
                        request: Optional[Request] = None, simulate=False) -> Result:
        """The same for several at once. Without `account_id`, a new investment account called `name`. `value`: what it is worth at the end of `day`."""
        raise StorageError(NOT_MANAGED)

    def starts(self) -> dict:
        """The accounts whose opening balance is worked out by the app: {name: {"from": first day that its statements cover, "known": bool}}, or {name: None}
        if it has had no statement nor balance yet. The ones that are not here have the one that the user, or their old data, said."""
        return {}

    # ------------------------------------------------------------ the first start
    example = False                     # is what it gives now an invented example?

    @property
    def is_untouched(self) -> bool:
        """Has there never been a movement, an investment nor a balance in it?"""
        return False

    def start_example(self, fill: Callable) -> None:
        """From now on it gives an invented example, that `fill(storage)` writes in an empty storage. The real data is somewhere else and is not touched."""
        raise StorageError(NOT_MANAGED)

    def end_example(self) -> None:
        """Delete the example, with everything that was changed in it."""

    def setup(self) -> Optional[dict]:
        """Where the user is in the first steps: {"steps": {name: "done" | "skipped"}, "other": names of other banks, "closed": bool}. None if they never saw them."""
        return None

    def save_setup(self, setup: dict) -> None:
        """It is not a change of the data, so it is not in the history."""
        raise StorageError(NOT_MANAGED)

    def set_balance(self, account_id: str, amount: float, day: str, request: Optional[Request] = None, simulate=False) -> Result:
        """The account had this money at the end of that day: its opening balance is the one that gives it."""
        raise StorageError(NOT_MANAGED)

    def open_transfers(self) -> int:
        """How many transfers of an import wait for the statement of their other bank."""
        return 0

    def save_category(self, category_id: Optional[str], name: str, request: Optional[Request] = None, simulate=False, about: Optional[dict] = None) -> Result:
        """Create it (without id) or change it. Creating one that is archived brings it back. `about`: `group_id`, `color` and `icon` (ft/looks.py),
        only the ones that change."""
        raise StorageError(NOT_MANAGED)

    # ------------------------------------------------------------ groups of categories. No movement changes, nor any total
    def save_group(self, group_id: Optional[str], fields: dict, request: Optional[Request] = None, simulate=False) -> Result:
        """Create it (without id) or change it: `name`, `color`, `icon`, `budget` (None = the sum of its categories) and `categories`, the ids of the
        ones in it, in order. What is not given stays as it is. Creating one that was removed brings it back."""
        raise StorageError(NOT_MANAGED)

    def remove_group(self, group_id: str, request: Optional[Request] = None, simulate=False) -> Result:
        """Its categories stay, without a group."""
        raise StorageError(NOT_MANAGED)

    def save_group_budgets(self, budgets: dict, request: Optional[Request] = None, simulate=False) -> Result:
        """{group id: amount or None}, all in one action."""
        raise StorageError(NOT_MANAGED)

    def arrange(self, groups: List[dict], loose: List[dict], removed: List[str] = (), request: Optional[Request] = None, simulate=False) -> Result:
        """Everything in its place, in one action. `groups`: {"id" or None, "name", "color", "icon", "categories"}, and each category {"id"}, or {"name", "color",
        "icon"} for a new one. `loose`: the ones without a group. Every group and category that is in use has to be somewhere."""
        raise StorageError(NOT_MANAGED)

    def shops(self, category_id: str) -> List[dict]:
        """The spending of a category by shop, the most expensive first: {"key", "ids", "total", "rule": the text that a rule would look for or None}.
        What does not say a shop is on its own, without key."""
        raise StorageError(NOT_MANAGED)

    def move_expenses(self, ids: List[str], source: str, target: dict, rules: List[str] = (), request: Optional[Request] = None, simulate=False) -> Result:
        """Give another category to these expenses of `source` (None: the ones without a category). `target`: {"id"} or a new one {"name", "group_id", "color", "icon"}. `rules`: texts that
        will go there from now on. One action. Undoing it leaves alone what was changed afterwards."""
        raise StorageError(NOT_MANAGED)

    def save_account(self, account_id: Optional[str], fields: dict, request: Optional[Request] = None, simulate=False) -> Result:
        """Create it or change it: `name`, `type`, `opening_balance` and, if they are given, `bank` (key of its reader), `cash` (id of
        the account that pays its investments), `ibans` and `cards`. What is not given stays as it is. """
        raise StorageError(NOT_MANAGED)

    def archive(self, section: str, record_id: str, archived: bool, request: Optional[Request] = None, sure=False, simulate=False) -> Result:
        """Put away a category or an account ("categories" | "accounts"), or bring it back. Their movements stay as they are."""
        raise StorageError(NOT_MANAGED)

    @abstractmethod
    def undo(self, action_id: str, simulate=False) -> Result:
        """Take back an action that is neither undone nor blocked by a later one: what it created is archived, what it
        archived is restored, what it changed goes back, and what it learned is forgotten."""
