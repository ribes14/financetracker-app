"""Stored movements as the app sees them: a dict whose fields depend on its section."""
from ..categories import stored_description

TEXT_FIELD = {'expenses': 'expense', 'incomes': 'income'}       # the sections that can be edited


def find(data, section, rid):
    return next((r for r in data.get(section, []) if rid and r.get('id') == rid), None)


def category_ids(data):
    return {c['category']: c['id'] for c in data.get('categories', []) if c.get('id')}


def get_fields(section, rec, keys):
    return {k: rec.get(TEXT_FIELD[section]) if k == 'text' else rec.get('category') for k in keys}


def set_fields(section, rec, fields):
    if 'text' in fields:
        rec[TEXT_FIELD[section]] = fields['text']
    if 'category' in fields:
        rec['category'] = fields['category']


def to_record(e, rid, categories=()):
    """An entry once it is stored: (section, record)."""
    if e['kind'] == 'transfer':
        return 'transfers', {"id": rid, "transaction": e['description'], "amount": e['amount'], "date": e['date'],
                             "account": e['from'], "from": e['from'], "to": e['to']}
    if e['kind'] in ('expense', 'refund'):
        return 'expenses', {"id": rid, "expense": stored_description(e),
                            "amount": -e['amount'] if e['kind'] == 'refund' else e['amount'], "date": e['date'],
                            "category": e['category'] if e.get('category') in categories else "Uncategorized",
                            "account": e['account']}
    gross = e.get('gross_amount')
    return 'incomes', {"id": rid, "income": stored_description(e), "amount": e['amount'],
                       "grossAmount": gross if gross is not None else e['amount'],
                       "withholdingTax": e.get('withholding_tax') or 0.0, "netAmount": e['amount'],
                       "date": e['date'], "account": e['account']}
