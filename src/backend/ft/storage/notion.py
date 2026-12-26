"""Movements in Notion, with a local copy and everything else in JSON files of the data folder.

Nothing here is a transaction: Notion saves page by page. So the order of the writes matters. The history is saved
after every unit, before the local copy, and a crash half-way can still be undone.
"""
import copy
import json
import os
import time
from datetime import datetime

from notion_client import Client
from notion_client.errors import APIResponseError

from ..categories import original_description, stored_description
from ..cells import clean_link, parse_amount, parse_date
from ..journal import inverse, load_journal, new_action, record_action
from ..rules import load_learned, load_rules, save_learned
from ..trades import load_trades, merge_trades, save_trades
from .base import HalfDone, NotReady, Result, ReviewedImport, Storage, StorageError, UndoIncomplete
from .notion_ids import databases_from_env, missing_databases
from .records import category_ids, find, get_fields, set_fields, to_record

_TITLE = {'expenses': 'Expense', 'incomes': 'Income'}
_SECTIONS = ('incomes', 'expenses', 'transfers', 'categories', 'accounts')


def _empty():
    return {s: [] for s in _SECTIONS}


# ---------------------------------------------------------------- Notion's own format
def _value(prop):
    if not prop: return ""
    ptype = prop.get("type")
    if ptype == "title":
        return "".join([t.get("plain_text", "") for t in prop.get("title", [])])
    elif ptype == "rich_text":
        return "".join([t.get("plain_text", "") for t in prop.get("rich_text", [])])
    elif ptype == "number":
        return prop.get("number") or 0.0
    elif ptype == "select":
        return prop.get("select", {}).get("name", "") if prop.get("select") else ""
    elif ptype == "date":
        return prop.get("date", {}).get("start", "") if prop.get("date") else ""
    elif ptype == "formula":
        f = prop.get("formula", {})
        return f.get(f.get("type"))
    elif ptype == "relation":
        rel = prop.get("relation", [])
        return rel[0].get("id") if rel else ""
    return ""


def _title(text):
    return {"title": [{"text": {"content": text}}]}


def _relation(page_id):
    return {"relation": [{"id": page_id}]}


def _properties(e, acc_ids, cat_ids):
    """The page of one entry: (section, properties)."""
    date = {"start": e['date']}
    bank_id = acc_ids.get((e.get('sources') or [{}])[0].get('bank'))
    if e['kind'] == 'transfer':
        props = {"Amount": {"number": e['amount']}, "Date": {"date": date}, "Transactions": _title(e['description']),
                 "From Account": _relation(acc_ids[e['from']]), "To Account": _relation(acc_ids[e['to']])}
        if bank_id:
            props["Account"] = _relation(bank_id)
        return 'transfers', props
    acc_id = acc_ids[e['account']]
    if e['kind'] in ('expense', 'refund'):
        amount = -e['amount'] if e['kind'] == 'refund' else e['amount']
        props = {"Amount": {"number": amount}, "Date": {"date": date}, "Expense": _title(stored_description(e)),
                 "Account": _relation(acc_id)}
        cat_id = cat_ids.get(e.get('category'))
        if cat_id:
            props["Category"] = _relation(cat_id)
        return 'expenses', props
    props = {"Amount": {"number": e['amount']}, "Date": {"date": date}, "Income": _title(stored_description(e)),
             "Account": _relation(acc_id), "Accounts": _relation(acc_id)}
    if e.get('gross_amount') is not None:
        props["Gross Amount"] = {"number": float(e['gross_amount'])}
    if e.get('withholding_tax') is not None:
        props["Withholding Tax"] = {"number": float(e['withholding_tax'])}
    return 'incomes', props


def _retry(fn, **kwargs):
    """A Notion call with retry on rate limits / transient errors."""
    for attempt in range(4):
        try:
            return fn(**kwargs)
        except APIResponseError as e:
            if attempt < 3 and (e.status == 429 or e.status >= 500):
                time.sleep(1.5 * (attempt + 1))
                continue
            raise


# ---------------------------------------------------------------- writing, for real or not
class _LiveRun:
    """Every write of an operation goes through here, so a simulation is the same code with the writes left out."""

    def __init__(self, storage):
        self.storage = storage

    def create(self, section, properties):
        s = self.storage
        return _retry(s.client.pages.create, parent={"database_id": s.databases[section]}, properties=properties)['id']

    def update(self, page_id, **changes):
        _retry(self.storage.client.pages.update, page_id=page_id, **changes)

    def pause(self):
        time.sleep(self.storage.push_delay)     # stay under Notion's ~3 requests/second

    def local(self, write, *args):
        """Any change to local files: run.local(self._save, data)."""
        write(*args)


class _SimulatedRun(_LiveRun):
    def create(self, section, properties):
        return 'simulated'

    def update(self, page_id, **changes):
        pass

    def pause(self):
        pass

    def local(self, write, *args):
        pass


class NotionStorage(Storage):
    outside = True

    def __init__(self, data_dir, lock, client=None, databases=None, push_delay=0.34):
        self.client, self.databases, self.push_delay = client, dict(databases or {}), push_delay
        self._dir, self._lock = data_dir, lock
        self._file = os.path.join(data_dir, 'processed', 'finance_data.json')
        self._last = _empty()                   # last data seen: what is shown while there is no file
        os.makedirs(os.path.dirname(self._file), exist_ok=True)

    @classmethod
    def from_env(cls, data_dir, lock):
        token = os.environ.get('NOTION_TOKEN', '')
        return cls(data_dir, lock, client=Client(auth=token) if token else None,
                   databases=databases_from_env(),
                   push_delay=float(os.environ.get('PUSH_DELAY', '0.34')))

    def _run(self, simulate):
        return (_SimulatedRun if simulate else _LiveRun)(self)

    # ------------------------------------------------------------ local files
    def _save(self, data):
        """Atomic write so a crash can never leave a half-written finance_data.json."""
        tmp = self._file + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, self._file)

    def _read_json(self, name, default):
        try:
            with open(os.path.join(self._dir, name), encoding='utf-8') as f:
                return json.load(f)
        except FileNotFoundError:
            return default

    def _write_json(self, name, value):
        path = os.path.join(self._dir, name)
        with open(path + '.tmp', 'w', encoding='utf-8') as f:
            json.dump(value, f, indent=1, ensure_ascii=False)
        os.replace(path + '.tmp', path)

    # ------------------------------------------------------------ state and reading
    @property
    def can_sync(self):
        return self.client is not None

    def check_ready(self):
        if self.client is None:
            raise NotReady('NOTION_TOKEN is not configured on the server')
        why = self.unknown_databases()
        if why:
            raise NotReady(why)

    def unknown_databases(self):
        """What to write in .env, if it does not say where the data is in Notion. '' if it does."""
        missing = missing_databases(self.databases)
        return missing and (f"The app does not know where your data is in Notion: write {', '.join(missing)} in .env (only the "
                            "identifier, not the whole link). Until then it only shows its local copy, and Notion is not touched. "
                            "They are in the link of each one.") or ''

    def load(self):
        if os.path.exists(self._file):
            with open(self._file, 'r', encoding='utf-8') as f:
                return json.load(f)
        return _empty()

    def load_for_screens(self):
        if not os.path.exists(self._file):
            return dict(copy.deepcopy(self._last), last_synced=self._last.get('last_synced') or None)
        data = self.load()
        if not data.get('last_synced'):
            data['last_synced'] = datetime.fromtimestamp(os.path.getmtime(self._file)).strftime('%H:%M on %d/%m/%Y')
        return data

    def accounts(self):
        return {clean_link(_value(p.get("properties", {}).get("Account"))): p.get('id') for p in self._pages('accounts')}

    def rules(self):
        return load_rules(self._dir)

    def trades(self):
        return load_trades(self._dir)

    def history(self):
        return load_journal(self._dir)

    def settings(self):
        return self._read_json('settings.json', {})

    def covered(self):
        return self._read_json('coverage.json', {})

    # ------------------------------------------------------------ sync
    def _pages(self, database):
        self.check_ready()
        results = []
        has_more = True
        next_cursor = None
        while has_more:
            resp = self.client.databases.query(database_id=self.databases[database], start_cursor=next_cursor)
            results.extend(resp.get("results", []))
            has_more = resp.get("has_more", False)
            next_cursor = resp.get("next_cursor")
        return results

    def sync(self, before_save):
        """Pull all 5 Notion databases into finance_data.json (ids included so rows can be edited/retired later)."""
        self.check_ready()
        with self._lock:
            data = _empty()
            category_map = {}
            for p in self._pages('categories'):
                props = p.get("properties", {})
                name = clean_link(_value(props.get("Category")))
                category_map[p.get('id')] = name
                data['categories'].append({
                    "id": p.get('id'),
                    "category": name,
                    "monthlyBudget": parse_amount(_value(props.get("Monthly Budget"))),
                    "expenseThisMonth": parse_amount(_value(props.get("Expense This Month"))),
                    "usage": float(str(_value(props.get("Usage"))).replace('%', '') or 0)
                })

            account_map = {}
            for p in self._pages('accounts'):
                props = p.get("properties", {})
                name = clean_link(_value(props.get("Account")))
                account_map[p.get('id')] = name
                data['accounts'].append({
                    "id": p.get('id'),
                    "account": name,
                    "balance": parse_amount(_value(props.get("Balance"))),
                    "initialAmount": parse_amount(_value(props.get("Initial Amount"))),
                    "totalExpenses": parse_amount(_value(props.get("Total Expenses"))),
                    "totalIncome": parse_amount(_value(props.get("Total Income")))
                })

            for p in self._pages('incomes'):
                props = p.get("properties", {})
                amt = _value(props.get("Amount"))
                gross = _value(props.get("Gross Amount"))
                tax = _value(props.get("Withholding Tax"))
                if amt:
                    acc_id = _value(props.get("Accounts")) or _value(props.get("Account"))
                    amt_val = parse_amount(amt)
                    data['incomes'].append({
                        "id": p.get('id'),
                        "income": clean_link(_value(props.get("Income"))),
                        "amount": amt_val,
                        "grossAmount": parse_amount(gross) if gross else amt_val,
                        "withholdingTax": parse_amount(tax) if tax else 0.0,
                        "netAmount": amt_val,
                        "date": parse_date(_value(props.get("Date"))),
                        "account": account_map.get(acc_id, clean_link(acc_id))
                    })

            for p in self._pages('expenses'):
                props = p.get("properties", {})
                amt = _value(props.get("Amount"))
                if amt:
                    cat_id = _value(props.get("Category"))
                    acc_id = _value(props.get("Account"))
                    data['expenses'].append({
                        "id": p.get('id'),
                        "expense": clean_link(_value(props.get("Expense"))),
                        "amount": parse_amount(amt),
                        "date": parse_date(_value(props.get("Date"))),
                        "category": category_map.get(cat_id, clean_link(cat_id)) or "Uncategorized",
                        "account": account_map.get(acc_id, clean_link(acc_id))
                    })

            for p in self._pages('transfers'):
                props = p.get("properties", {})
                amt = _value(props.get("Amount"))
                if amt:
                    acc_id = _value(props.get("Account"))
                    from_id = _value(props.get("From Account"))
                    to_id = _value(props.get("To Account"))
                    data['transfers'].append({
                        "id": p.get('id'),
                        "transaction": clean_link(_value(props.get("Transactions") or props.get("Transaction"))),
                        "amount": parse_amount(amt),
                        "date": parse_date(_value(props.get("Date"))),
                        "account": account_map.get(acc_id, clean_link(acc_id)),
                        "from": account_map.get(from_id, clean_link(from_id)),
                        "to": account_map.get(to_id, clean_link(to_id))
                    })

            data['last_synced'] = datetime.now().strftime('%H:%M on %d/%m/%Y')
            data['last_synced_iso'] = datetime.now().isoformat(timespec='seconds')
            before_save()
            self._save(data)
            self._last = data
            return data

    # ------------------------------------------------------------ writing outside the history
    def replace_sections(self, sections):
        """Starts from the file: after a restart nothing has been seen yet. All or nothing, also in memory."""
        data = {**_empty(), **(self.load() if os.path.exists(self._file) else self._last)}
        data.update(sections)
        self._save(data)
        self._last = data
        return data

    def save_analysis(self, trades, shop_types, accounts=()):
        if trades:
            save_trades(self._dir, merge_trades(self.trades(), trades))
        learned = load_learned(self._dir)
        if shop_types != learned.get('shop_types', {}):
            save_learned(self._dir, dict(learned, shop_types=shop_types))

    def mark_covered(self, files, statement=None):
        seen = self.covered()
        for f in files:
            if f.get('to'):
                seen[f['bank']] = max(seen.get(f['bank'], ''), f['to'])
        self._write_json('coverage.json', seen)

    def save_settings(self, settings):
        self._write_json('settings.json', settings)

    def categorize(self, pairs, simulate=False):
        """Only in Notion: the local copy gets the new categories with the next sync."""
        self.check_ready()
        run = self._run(simulate)
        with self._lock:
            data = self.load()
        names = {c.get('id'): c.get('category') for c in data.get('categories', [])}
        steps = []
        for expense_id, category_id in pairs:
            run.update(expense_id, properties={"Category": _relation(category_id)})
            rec = find(data, 'expenses', expense_id) or {}
            steps.append({'op': 'updated', 'section': 'expenses', 'id': expense_id, 'before': {'category': rec.get('category')},
                          'after': {'category': names.get(category_id, category_id)}})
            rec['category'] = steps[-1]['after']['category']
        return Result(steps=steps)

    # ------------------------------------------------------------ import
    def commit_import(self, reviewed: ReviewedImport, simulate=False):
        run, plan, data = self._run(simulate), reviewed.plan, self.load()
        cat_ids = category_ids(data)
        pushed, failed, retired = [], [], []
        spans = [f"{f['bank']} {f['from']} to {f['to']}" for f in plan.get('files', []) if f.get('to')]
        action = new_action('import', 'Statement import', files=spans, total=0)
        for unit in reviewed.units:
            done, error = self._push_unit(run, unit, reviewed.accounts, cat_ids)
            if error is not None:
                failed.extend({'id': e['id'], 'description': e['description'], 'error': error} for e in unit)
                continue
            for e, page_id in done:
                section, rec = to_record(e, page_id, cat_ids)
                data.setdefault(section, []).append(rec)
                pushed.append(e['id'])
                action['steps'].append({'op': 'created', 'section': section, 'record': rec})
                action['total'] = len(pushed)
            run.local(record_action, self._dir, action)     # after every unit: a crash half-way can still be undone
            for e in unit:
                if e['id'] in reviewed.retire_for:
                    self._retire_old(run, e, plan, data, action, retired, failed)
        if pushed or retired:
            run.local(self._save, data)
        costs = self._save_costs(run, reviewed, pushed)
        learned = self._learn(run, reviewed, pushed)
        if pushed:
            action['learned'] = dict(learned, costs=costs)
            run.local(record_action, self._dir, action)
        if not failed:
            run.local(self.mark_covered, plan['files'])
        return Result(steps=action['steps'], action_id=action['id'] if pushed else None, saved=pushed, failed=failed, retired=retired)

    def _push_unit(self, run, unit, acc_ids, cat_ids):
        """Create the pages of a unit: ([(entry, page id)], None), or ([], error) with the pages taken back."""
        done = []
        try:
            for e in unit:
                done.append((e, run.create(*_properties(e, acc_ids, cat_ids))))
                run.pause()
            return done, None
        except Exception as ex:
            print(f"push failed for {unit[min(len(done), len(unit) - 1)]['description']}: {ex}")
            error = str(ex)
        for _, page_id in done:          # never leave half a sale behind
            try:
                run.update(page_id, archived=True)
            except Exception as undo_ex:
                error += f' - and Notion page {page_id} could not be undone, delete it by hand ({undo_ex})'
        return [], error

    def _retire_old(self, run, e, plan, data, action, retired, failed):
        """Archive the old transfer with a missing account that this entry replaces."""
        for r in plan.get('repairs', []):
            if r['entry_id'] != e['id']:
                continue
            if not r.get('transfer_id'):
                retired.append({'id': e['id'], 'error': 'old transfer has no stored id - run Sync Now once and retry'})
                continue
            try:
                run.update(r['transfer_id'], archived=True)
                action['steps'] += [{'op': 'archived', 'section': 'transfers', 'record': t}
                                    for t in data.get('transfers', []) if t.get('id') == r['transfer_id']]
                data['transfers'] = [t for t in data.get('transfers', []) if t.get('id') != r['transfer_id']]
                retired.append({'id': e['id'], 'retired': r['transfer']})
            except Exception as ex:
                print(f"retiring old transfer failed for {e['description']}: {ex}")
                failed.append({'id': e['id'], 'description': e['description'], 'error': str(ex)})

    def _save_costs(self, run, reviewed, pushed):
        """Keep the typed purchase costs of the sales that went in. Returns their trade ids."""
        if not reviewed.costs:
            return []
        ledger = self.trades()
        done = {e['trade']['id'] for unit in reviewed.units for e in unit if e.get('trade') and e['id'] in pushed}
        for tid in done & reviewed.costs.keys() & ledger.keys():
            ledger[tid]['manual_cost'] = reviewed.costs[tid]
        run.local(save_trades, self._dir, ledger)
        return sorted(done & reviewed.costs.keys())

    def _learn(self, run, reviewed, pushed):
        """Remember accounts and answers of what went in. Returns what is new, so that undo can forget it."""
        learned = load_learned(self._dir)
        before = copy.deepcopy(learned)
        if pushed:
            for iban, acc in (reviewed.plan.get('learn_ibans') or {}).items():
                learned.setdefault('ibans', {})[iban] = acc
        for eid, person, kind in reviewed.people:
            if eid in pushed:
                learned.setdefault('people', {})[person] = kind
        for eid, hint in reviewed.hints:
            if eid in pushed:
                learned.setdefault('hints', []).append(hint)
        run.local(save_learned, self._dir, learned)
        return {'ibans': [k for k in learned.get('ibans', {}) if k not in before.get('ibans', {})],
                'people': {k: before.get('people', {}).get(k) for k, v in learned.get('people', {}).items()
                           if before.get('people', {}).get(k) != v},
                'hints': learned.get('hints', [])[len(before.get('hints', [])):]}

    # ------------------------------------------------------------ clean-up and edits
    def _stored(self, data, section, rid):
        rec = find(data, section, rid)
        if not rec:
            raise StorageError('the movement no longer exists')
        return rec

    def confirm_income(self, income_id, simulate=False):
        inc = self._stored(self.load(), 'incomes', income_id)
        action = new_action('keep', inc['income'], keep=inc['id'], total=inc['amount'])
        self._run(simulate).local(record_action, self._dir, action)
        return Result(action_id=action['id'])

    def replace_income(self, income_id, entry, simulate=False):
        run, data = self._run(simulate), self.load()
        inc, cat_ids = self._stored(data, 'incomes', income_id), category_ids(data)
        acc_ids = {a['account']: a['id'] for a in data.get('accounts', []) if a.get('id')}
        try:
            self.check_ready()
            page_id = run.create(*_properties(entry, acc_ids, cat_ids))
        except Exception as ex:
            raise StorageError(str(ex)) from ex
        try:
            run.update(inc['id'], archived=True)
        except Exception as ex:
            try:
                run.update(page_id, archived=True)
            except Exception as undo_ex:
                raise HalfDone(f"delete Notion page {page_id} by hand ({undo_ex})") from undo_ex
            raise StorageError(str(ex)) from ex
        section, rec = to_record(entry, page_id, cat_ids)
        rec['date'] = inc['date']
        data['incomes'] = [r for r in data['incomes'] if r.get('id') != inc['id']]
        data.setdefault(section, []).append(rec)
        action = new_action('refund', inc['income'], total=inc['amount'])
        action['steps'] = [{'op': 'archived', 'section': 'incomes', 'record': inc},
                           {'op': 'created', 'section': section, 'record': rec}]
        run.local(record_action, self._dir, action)
        run.local(self._save, data)
        return Result(steps=action['steps'], action_id=action['id'])

    def _write_fields(self, run, section, rid, fields, cat_ids):
        """Write text and/or category of a stored movement to Notion."""
        props = {}
        if 'text' in fields:
            props[_TITLE[section]] = _title(fields['text'])
        if 'category' in fields:
            cat = cat_ids.get(fields['category'])
            props['Category'] = _relation(cat) if cat else {'relation': []}
        run.update(rid, properties=props)

    def edit(self, section, movement_id, fields, simulate=False):
        run, data = self._run(simulate), self.load()
        rec = self._stored(data, section, movement_id)
        before = get_fields(section, rec, fields)
        try:
            self.check_ready()
            self._write_fields(run, section, rec['id'], fields, category_ids(data))
        except Exception as ex:
            raise StorageError(str(ex)) from ex
        set_fields(section, rec, fields)
        action = new_action('edit', original_description(get_fields(section, rec, ['text'])['text']))
        action['steps'] = [{'op': 'updated', 'section': section, 'id': rec['id'], 'before': before, 'after': fields}]
        run.local(record_action, self._dir, action)
        run.local(self._save, data)
        return Result(steps=action['steps'], action_id=action['id'], record=rec)

    # ------------------------------------------------------------ undo
    def undo(self, action_id, simulate=False):
        """Steps run newest first; what fails stays pending and can be retried."""
        run, data = self._run(simulate), self.load()
        action = next((a for a in self.history() if a['id'] == action_id), None)
        if not action:
            raise StorageError('This change was not found.')
        cat_ids, undone = category_ids(data), []
        try:
            if action['steps']:
                self.check_ready()
            for step in list(reversed(action['steps'])):
                self._undo_step(run, step, data, cat_ids)
                action['steps'].remove(step)
                undone.append(inverse(step))
                run.local(record_action, self._dir, action)
                run.local(self._save, data)
                run.pause()
        except Exception as ex:
            raise UndoIncomplete(len(action['steps']), ex) from ex
        action['undone'] = True
        run.local(record_action, self._dir, action)
        run.local(self._forget, action.get('learned') or {})
        if action['type'] == 'import':      # those days are missing again: fall back to what is still stored
            run.local(self._write_json, 'coverage.json', {})
        return Result(steps=undone, action_id=action['id'])

    def _undo_step(self, run, step, data, cat_ids):
        section = step['section']
        if step['op'] == 'updated':
            rec = find(data, section, step['id'])
            if not rec:
                raise RuntimeError('the movement no longer exists')
            if get_fields(section, rec, step['after']) != step['after']:
                raise RuntimeError('it was changed again in Notion')
            self._write_fields(run, section, step['id'], step['before'], cat_ids)
            set_fields(section, rec, step['before'])
            return
        rid = step['record']['id']
        try:
            run.update(rid, archived=step['op'] == 'created')
        except APIResponseError as ex:
            if step['op'] != 'created' or (ex.status != 404 and 'archived' not in str(ex)):
                raise                           # a page that you already deleted by hand counts as undone
        data[section] = [r for r in data.get(section, []) if r.get('id') != rid]
        if step['op'] == 'archived':
            data[section].append(step['record'])

    def _forget(self, learned):
        """Drop what the app learned from an import that was undone."""
        now = load_learned(self._dir)
        for iban in learned.get('ibans', []):
            now.get('ibans', {}).pop(iban, None)
        for person, old in learned.get('people', {}).items():
            now.setdefault('people', {}).pop(person, None)
            if old:
                now['people'][person] = old
        for hint in learned.get('hints', []):
            if hint in now.get('hints', []):
                now['hints'].remove(hint)
        save_learned(self._dir, now)
        if learned.get('costs'):
            ledger = self.trades()
            for tid in learned['costs']:
                ledger.get(tid, {}).pop('manual_cost', None)
            save_trades(self._dir, ledger)
