from dataclasses import dataclass, field
from typing import Optional


@dataclass
class Leg:
    """One raw bank row, normalised. `amount` is signed from the point of view of `source`."""
    source: str                      # account the statement belongs to, by name. The reader puts the name of the bank and the planner the real one
    date: str                        # ISO "YYYY-MM-DDTHH:MM:SS"
    amount: float                    # signed
    description: str
    raw_type: str = ""
    counterparty: str = ""
    counterparty_iban: str = ""
    balance_after: Optional[float] = None
    fee: float = 0.0
    extra: dict = field(default_factory=dict)   # gross_amount / withholding_tax ...
    row: int = 0                     # row number in the file (for messages)
    file: str = ""
    forced_kind: Optional[str] = None  # reader-level decision: 'expense' | 'income' | 'transfer'
    note: str = ""
    ref: str = ""                    # the bank's own identifier of the row, if it gives one
    bank: str = ""                   # key of its reader (ft/readers)
    wallet: str = ""                 # investment account of a purchase or a sale, by name
    raw: str = ""                    # hash of the row as the bank wrote it, if the way of reading it can change (ft/layouts.py)
    newest_first: Optional[bool] = None     # order of the rows of its file. None = the one that its reader says


@dataclass
class Ignored:
    file: str
    row: int
    reason: str
    text: str
