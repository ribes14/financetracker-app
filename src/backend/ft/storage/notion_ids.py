"""Where the data is in Notion. Apart from notion.py, so that knowing it does not bring anything able to write there.

It only comes from the configuration: each installation has its own databases, and there is nothing to guess."""
import os
import re

SECTIONS = ('incomes', 'expenses', 'transfers', 'categories', 'accounts')


def _variable(section):
    return 'NOTION_DB_' + section.upper()


def databases_from_env(env=os.environ) -> dict:
    """{section: id} of the ones that are written. A whole link is not an id, so it counts as missing."""
    found = {s: env.get(_variable(s), '').strip() for s in SECTIONS}
    return {s: v for s, v in found.items() if re.fullmatch(r'[\w-]+', v)}


def missing_databases(databases: dict) -> list:
    """The variables that are still to be written."""
    return [_variable(s) for s in SECTIONS if not databases.get(s)]
