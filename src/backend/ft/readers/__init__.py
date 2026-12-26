"""The formats of bank statement that the app can read. To add one: write its module, with a `Reader`, and put it here.
The tests of test_layouts.py show it step by step."""
from typing import Optional

from . import imagin, myinvestor, revolut, trade_republic
from .base import Reader, Statement, is_newest_first, wallet_name            # noqa: F401 (used from here)

READERS = {r.key: r for r in (imagin.READER, revolut.READER, trade_republic.READER, myinvestor.READER)}
BY_NAME = {r.name: r for r in (imagin.READER, revolut.READER, trade_republic.READER)}
# ^ only for data that knows an account by its name: Notion, a ZIP, old rows. No more are added: an account called like a newer one was already something else


def find_reader(text: str) -> Optional[Reader]:
    """Whose file this is, from its content (never from the filename)."""
    return next((r for r in READERS.values() if r.detect(text)), None)
