from flask import Flask, request, jsonify, send_from_directory, send_file, Response, after_this_request, redirect, g, has_app_context
import os
import re
import zipfile
import csv
import json
import time
import hmac
import hashlib
import html
import io
import threading
from urllib.parse import quote, unquote
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from datetime import datetime, timedelta
from werkzeug.utils import secure_filename
import shutil

from ft.accounts import SET_ASIDE, Accounts, by_name_of_bank
from ft import layouts
from ft.attempts import Attempts, client_address, read_proxies
from ft.backup import FOLDER as BACKUP_FOLDER, BackupError, make_backup
from ft.cells import clean_link, parse_amount, parse_date
from ft.readers import READERS, find_reader
from ft.planner import balance_check, build_plan
from ft.rules_file import MAX_DAYS
from ft.categories import Memory, original_description, with_note
from ft import forms, groups
from ft.own import ELSEWHERE, owner
from ft.cleanup import candidates, is_shop
from ft import example
from ft.export import pack
from ft.journal import blocked_by, changes, public, reviewed_ids
from ft.shops import guess
from ft.storage import HalfDone, NeedsConfirmation, NotReady, Refused, ReviewedImport, StorageError, UndoIncomplete, open_storage
from ft.storage.records import TEXT_FIELD, category_ids, find, get_fields
from ft.sheet import as_csv
from ft.trades import compute, gain_entry, loss_category
from ft.util import norm

# ---------------------------------------------------------------- configuration (all secrets via environment)
APP_PASSWORD = os.environ.get('APP_PASSWORD', '')
DATA_DIR = os.environ.get('DATA_DIR', '/app/data')

app = Flask(__name__, static_folder='../frontend', static_url_path='')

UPLOAD_FOLDER = os.path.join(DATA_DIR, 'uploads')
PROCESSED_FOLDER = os.path.join(DATA_DIR, 'processed')
BATCH_FOLDER = os.path.join(DATA_DIR, 'batches')
ALLOWED_EXTENSIONS = {'zip'}
for _d in (UPLOAD_FOLDER, PROCESSED_FOLDER, BATCH_FOLDER):
    os.makedirs(_d, exist_ok=True)

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB max

data_lock = threading.RLock()
store = open_storage(DATA_DIR, data_lock)       # everything the app keeps goes through here (see ft/storage/base.py)
# What to do when something on the screen is no longer there
TRY_AGAIN = 'sync and try again' if store.outside else 'reload the page and try again'
AUTH_FAIL_DELAY = float(os.environ.get('AUTH_FAIL_DELAY', '1.0'))


MAX_FAILURES, FAIL_WINDOW = 8, 15 * 60
_attempts = Attempts(MAX_FAILURES, FAIL_WINDOW)
_password_lock = threading.Lock()
TRUSTED_PROXIES = read_proxies(os.environ.get('TRUSTED_PROXIES', ''))       # whose X-Forwarded-For is believed
SESSION_DAYS = 180
DEVICE_DAYS = 400            # the most that browsers accept
PUBLIC_PATHS = {'/api/health', '/login', '/logout', '/manifest.webmanifest', '/sw.js'}
PUBLIC_PREFIXES = ('/icons/',)


def _client_key():
    """Whose failures are counted together. A browser that entered before has its own count: inside Docker everybody
    may come from the same address, and an attacker would leave the owner out."""
    device = _read_cookie('ft_device', 'ft-device').get('d')
    if device:
        return f'device {device}'
    return client_address(request.remote_addr, request.headers.get('X-Forwarded-For', ''), TRUSTED_PROXIES)


def _is_https():
    """Only to mark cookies as Secure. Believed from anyone, unlike X-Forwarded-For: who invents it only makes the
    cookies of their own browser stricter, and asking for TRUSTED_PROXIES would take the mark from who has HTTPS now."""
    return request.is_secure or request.headers.get('X-Forwarded-Proto', '').split(',')[0].strip() == 'https'


def _secret():
    """Random signing key, created once and kept in the data volume (never in git)."""
    path = os.path.join(DATA_DIR, 'secret_key')
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w') as f:
            f.write(os.urandom(32).hex())
    with open(path) as f:
        return f.read().strip()


def _fingerprint():
    # changing APP_PASSWORD invalidates every existing login cookie
    return hashlib.sha256(('ft|' + APP_PASSWORD).encode()).hexdigest()[:16]


def _serializer(salt):
    return URLSafeTimedSerializer(_secret(), salt=salt)


def _read_cookie(name, salt, max_age=None):
    raw = request.cookies.get(name)
    if not raw:
        return {}
    try:
        return _serializer(salt).loads(raw, max_age=max_age)
    except (BadSignature, SignatureExpired):
        return {}


def _cookie_ok():
    return _read_cookie('ft_session', 'ft-session', SESSION_DAYS * 86400).get('p') == _fingerprint()


def _set_cookie(resp, name, value, days):
    resp.set_cookie(name, value, max_age=days * 86400, httponly=True, samesite='Lax', secure=_is_https())


def _remember_device(resp, session):
    """This browser has entered: from now on its failures are counted apart. It opens nothing, so it outlives the
    session, logging out and a change of password. It comes from the session, so that one session makes only one."""
    device = hashlib.sha256(session.encode()).hexdigest()[:16]
    _set_cookie(resp, 'ft_device', _serializer('ft-device').dumps({'d': device}), DEVICE_DAYS)
    return resp


def _try_password(password):
    """(is it right, seconds to wait before trying again). While blocked not even the right one is accepted: the answer
    would tell which one it is."""
    key = _client_key()
    with _password_lock:                # several at once cannot go over the limit
        wait = _attempts.wait(key)
        if wait:
            return False, wait
        if hmac.compare_digest((password or '').encode(), APP_PASSWORD.encode()):
            return True, 0
        _attempts.failed(key)
    time.sleep(AUTH_FAIL_DELAY)
    return False, 0


def _safe_next(value):
    """Only a path of this app. Browsers read a backslash as a slash and skip tabs and line breaks, so /\\site and
    /<tab>/site would go to another site. Also when they are written as %5C, in case something decodes them."""
    for v in (value or '', unquote(value or '')):
        if not v.startswith('/') or v.startswith('//') or re.search(r'[\x00-\x1f\x7f\\]', v):
            return '/'
    return value


@app.before_request
def _require_login():
    """Protect everything when APP_PASSWORD is set. A login cookie (180 days) is what the browser / installed app
    uses; HTTP Basic is still accepted for scripts. Failed attempts are slowed down and then blocked."""
    if not APP_PASSWORD:
        return None
    p = request.path
    if p in PUBLIC_PATHS or p.startswith(PUBLIC_PREFIXES):
        return None
    if _cookie_ok():                           # never blocked
        if p == '/' and not _read_cookie('ft_device', 'ft-device'):      # it entered before this cookie existed
            session = request.cookies['ft_session']
            after_this_request(lambda resp: _remember_device(resp, session))
        return None
    auth = request.authorization
    if auth:                                   # without a password there is nothing to count or to block
        ok, wait = _try_password(auth.password)
        if ok:
            return None
        if wait:
            return Response('Too many failed logins - try again later', 429, {'Retry-After': str(wait)})
    if p.startswith('/api/'):
        return jsonify({'error': 'login required'}), 401
    return redirect('/login?next=' + quote(request.full_path.rstrip('?') if request.method == 'GET' else '/'), 303)


_LOGIN_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>FinanceTracker - login</title><link rel="icon" type="image/svg+xml" href="/icons/icon.svg">
<style>body{font-family:system-ui,sans-serif;background:#f8fafc;display:flex;min-height:100vh;align-items:center;justify-content:center;margin:0}
form{background:#fff;padding:28px;border-radius:14px;box-shadow:0 4px 24px rgba(0,0,0,.08);width:min(340px,90vw)}
h1{display:flex;align-items:center;gap:10px;font-size:20px;margin:0 0 16px}input,button{width:100%;box-sizing:border-box;font-size:16px;padding:12px;border-radius:8px;border:1px solid #cbd5e1;margin-top:10px}
button{background:#4f46e5;color:#fff;border:0;font-weight:600;cursor:pointer}.err{color:#dc2626;font-size:14px;margin-top:8px}</style></head>
<body><form method="post" action="/login"><h1><img src="/icons/icon.svg" width="32" height="32" alt=""> FinanceTracker</h1>
<input type="text" name="username" value="finance" autocomplete="username" hidden>
<input type="password" name="password" placeholder="Password" autocomplete="current-password" autofocus required>
<input type="hidden" name="next" value="__NEXT__"><button type="submit">Log in</button>__ERR__</form></body></html>"""


@app.route('/login', methods=['GET', 'POST'])
def login():
    if not APP_PASSWORD:
        return redirect('/')
    nxt = _safe_next(request.values.get('next'))
    # the address goes last: nothing written in it is replaced afterwards
    page = lambda err='': _LOGIN_PAGE.replace('__ERR__', f'<div class="err">{err}</div>' if err else '').replace('__NEXT__', html.escape(nxt))
    if request.method == 'GET':
        return page()
    ok, wait = _try_password(request.form.get('password'))
    if wait:
        minutes = -(-wait // 60)
        return Response(page(f'Too many attempts - try again in {minutes} minute{"s" if minutes > 1 else ""}.'), 429, {'Retry-After': str(wait)})
    if ok:
        session = _serializer('ft-session').dumps({'p': _fingerprint()})
        resp = redirect(nxt, 303)
        _set_cookie(resp, 'ft_session', session, SESSION_DAYS)
        return _remember_device(resp, session)
    return Response(page('Wrong password.'), 401)


@app.route('/logout')
def logout():
    resp = redirect('/login', 303)
    resp.delete_cookie('ft_session')
    return resp


EXAMPLE_ONLY = 'You are looking at the example, with invented data. Close it first to use your own.'
# What brings, takes away or replaces real data. The example has its own, and these would mix them or give something that is not what it seems
_NOT_IN_EXAMPLE = ('/api/import/', '/api/upload', '/api/export', '/api/backup', '/api/formats/', '/api/rules/file', '/api/setup')


@app.before_request
def _keep_example_apart():
    """The example and the real data never meet. A page says which one it is showing: if it was changed in another tab, what it asks for would go to the wrong one."""
    if request.method != 'POST' or not request.path.startswith('/api/') or request.path.startswith('/api/example/'):
        return None
    showing = request.headers.get('X-Showing')
    if showing and (showing == 'example') != store.example:
        return _fail('Nothing was changed: this page was opened before you ' + ('closed' if showing == 'example' else 'opened') + ' the example. Reload it.', 409)
    if store.example and request.path.startswith(_NOT_IN_EXAMPLE):
        return _fail(EXAMPLE_ONLY, 409)
    return None


def backup(kind):
    """Copy the local data before an operation writes. Raises BackupError, so call it before the first write and
    outside any `except Exception` that would hide it. One request makes one copy: the state before it touched anything."""
    if store.example or (has_app_context() and g.get('backed_up')):         # an invented example is not worth a copy, and would push out the real ones
        return
    with data_lock:
        make_backup(DATA_DIR, kind)
    if has_app_context():
        g.backed_up = True


@app.errorhandler(413)
def _too_large(ex):
    message = f"This is too large: {app.config['MAX_CONTENT_LENGTH'] // 1048576} MB at most. Download a shorter period from your bank."
    return jsonify({'success': False, 'message': message, 'error': message}), 413


@app.errorhandler(BackupError)
def _no_backup(ex):
    print(f'backup failed: {ex.__cause__!r}')
    return jsonify({'success': False, 'message': str(ex), 'error': str(ex)}), 503


@app.errorhandler(StorageError)
def _storage_failed(ex):
    print(f'storage failed: {ex}')
    return jsonify({'success': False, 'message': str(ex), 'error': str(ex)}), 500


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def parse_csv_file(file_path):
    """Parse CSV file with proper handling of quoted fields"""
    rows = []
    try:
        with open(file_path, 'r', encoding='utf-8-sig') as f:
            # Remove BOM if present
            content = f.read()
            if content.startswith('\ufeff'):
                content = content[1:]
            
            reader = csv.DictReader(content.splitlines())
            for row in reader:
                rows.append(row)
    except Exception as e:
        print(f"Error parsing CSV {file_path}: {str(e)}")
    return rows

def process_incomes(csv_data):
    """Process incomes CSV data"""
    processed = []
    for row in csv_data:
        income = {
            'income': clean_link(row.get('Income', '')),
            'account': clean_link(row.get('Account') or row.get('Accounts', '')),
            'amount': parse_amount(row.get('Amount', 0)),
            'date': parse_date(row.get('Date', ''))
        }
        if income['amount'] > 0:
            processed.append(income)
    return processed

def process_expenses(csv_data):
    """Process expenses CSV data"""
    processed = []
    for row in csv_data:
        expense = {
            'expense': clean_link(row.get('Expense', '')),
            'account': clean_link(row.get('Account', '')),
            'amount': parse_amount(row.get('Amount', 0)),
            'category': clean_link(row.get('Category', 'Uncategorized')),
            'date': parse_date(row.get('Date', ''))
        }
        if expense['amount'] != 0:      # negative = money back
            processed.append(expense)
    return processed

def process_transfers(csv_data):
    """Process transfers CSV data"""
    processed = []
    for row in csv_data:
        transfer = {
            'transaction': clean_link(row.get('Transactions') or row.get('Transaction', 'Transfer')),
            'account': clean_link(row.get('Account', '')),
            'amount': parse_amount(row.get('Amount', 0)),
            'date': parse_date(row.get('Date', '')),
            'from': clean_link(row.get('From Account', '')),
            'to': clean_link(row.get('To Account', ''))
        }
        if transfer['amount'] > 0:
            processed.append(transfer)
    return processed

def process_categories(csv_data):
    """Process categories CSV data"""
    processed = []
    for row in csv_data:
        category = {
            'category': clean_link(row.get('Category', '')),
            'expenseThisMonth': parse_amount(row.get('Expense This Month', 0)),
            'monthlyBudget': parse_amount(row.get('Monthly Budget', 0)),
            'usage': float(row.get('Usage', '0').replace('%', '').strip() or 0)
        }
        processed.append(category)
    return processed

def process_accounts(csv_data):
    """Process accounts CSV data"""
    processed = []
    for row in csv_data:
        account = {
            'account': clean_link(row.get('Account', '')),
            'balance': parse_amount(row.get('Balance') or row.get('AccountBalance', 0)),
            'initialAmount': parse_amount(row.get('Initial Amount', 0)),
            'totalExpenses': parse_amount(row.get('Total Expenses', 0)),
            'totalIncome': parse_amount(row.get('Total income') or row.get('Total Income', 0)),
            'totalTransferIn': parse_amount(row.get('Total TransferIn', 0)),
            'totalTransferOut': parse_amount(row.get('Total TransferOut', 0))
        }
        processed.append(account)
    return processed

CSV_READERS = {'incomes': process_incomes, 'expenses': process_expenses, 'transfers': process_transfers,
               'categories': process_categories, 'accounts': process_accounts}


def process_zip_file(zip_path):
    """Extract and process all CSV files from the zip"""
    extract_path = os.path.join(PROCESSED_FOLDER, 'temp')
    
    # Clean up previous extraction
    if os.path.exists(extract_path):
        shutil.rmtree(extract_path)
    os.makedirs(extract_path)
    
    # Extract zip
    with zipfile.ZipFile(zip_path, 'r') as zip_ref:
        zip_ref.extractall(extract_path)
    
    # Find all CSV files
    csv_files = {}
    for root, dirs, files in os.walk(extract_path):
        for file in files:
            if file.endswith('.csv'):
                file_path = os.path.join(root, file)
                file_lower = file.lower()
                
                if 'income' in file_lower:
                    csv_files['incomes'] = file_path
                elif 'expense' in file_lower:
                    csv_files['expenses'] = file_path
                elif 'transfer' in file_lower:
                    csv_files['transfers'] = file_path
                elif 'categor' in file_lower:
                    csv_files['categories'] = file_path
                elif 'account' in file_lower:
                    csv_files['accounts'] = file_path
    
    # One table at a time, as they are read
    data = store.replace_sections((section, process(parse_csv_file(csv_files[section])))
                                  for section, process in CSV_READERS.items() if section in csv_files)
    
    # Clean up temp extraction
    shutil.rmtree(extract_path)
    
    return data

@app.route('/')
def index():
    """Serve the main HTML file"""
    return send_from_directory(app.static_folder, 'index.html')

@app.route('/<path:path>')
def static_files(path):
    """Serve static files"""
    return send_from_directory(app.static_folder, path)

@app.route('/api/upload', methods=['POST'])
def upload_file():
    """Handle ZIP file upload"""
    if 'file' not in request.files:
        return jsonify({'error': 'No file part'}), 400
    
    file = request.files['file']
    
    if file.filename == '':
        return jsonify({'error': 'No selected file'}), 400
    
    if file and allowed_file(file.filename):
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        filename = f"{timestamp}_{filename}"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        
        try:
            with data_lock:
                if not store.can_replace:
                    return jsonify({'error': 'Nothing was changed: this app already has data, and the file would take its place. '
                                             'It can only be used when the app is empty.'}), 409
                backup('upload')
                file.save(filepath)
                # Process the uploaded zip file
                data = process_zip_file(filepath)
            
            return jsonify({
                'success': True,
                'message': 'File processed successfully',
                'data': {
                    'incomes': len(data['incomes']),
                    'expenses': len(data['expenses']),
                    'transfers': len(data['transfers']),
                    'categories': len(data['categories']),
                    'accounts': len(data['accounts'])
                }
            }), 200
        except BackupError:
            raise
        except Exception as e:
            return jsonify({'error': f'Error processing file: {str(e)}'}), 500
    
    return jsonify({'error': 'Invalid file type. Only ZIP files are allowed'}), 400

@app.route('/api/data', methods=['GET'])
def get_data():
    """Get all processed financial data"""
    data = store.load_for_screens()
    setup = _setup(data) if store.can_manage else None
    return jsonify(dict(data, storage={'kind': 'notion' if store.outside else 'database', 'notice': store.notice},
                        **({'formats': _all_formats()} if store.can_manage else {}), **({'setup': setup} if setup else {}))), 200


def _taught():
    """The banks that the user taught (ft/layouts.py). None if the storage cannot keep them."""
    saved = store.formats()
    return None if saved is None else layouts.Formats(saved)


def _readers():
    taught = _taught()
    return READERS if taught is None else taught.all


def _all_formats():
    """What the app can read. The ones that the user taught have "layouts", and the ones they removed "removed" too."""
    out = [{'key': r.key, 'name': r.name, 'trades': r.trades} for r in READERS.values()]
    for f in store.formats() or []:
        about = [{'id': l['id'], 'columns': [n for n in l['spec']['header'] or [] if n], 'count': len(l['spec']['header'] or l['spec']['kinds'])} for l in f['layouts']]
        out.append({'key': f['key'], 'name': f['name'], 'trades': False, 'layouts': about, **({'removed': True} if f['removed'] else {})})
    return out


def _download(what, name, mimetype):
    resp = send_file(what, mimetype=mimetype, as_attachment=True, download_name=name)
    resp.headers['Cache-Control'] = 'no-store'
    return resp


NOT_HERE = 'Your data is not kept in this app: it only has a copy to show it.'


@app.route('/api/export', methods=['GET'])
def export():
    """Everything, in formats that can be read without the app (docs/EXPORTACION.md). It changes nothing."""
    if store.outside or store.example:
        said = EXAMPLE_ONLY if store.example else NOT_HERE
        return jsonify({'error': said, 'message': said}), 409
    return _download(io.BytesIO(pack(store.export())), f'financetracker-export-{datetime.now():%Y-%m-%d}.zip', 'application/zip')


@app.route('/api/backup', methods=['POST'])
def download_backup():
    """A safety copy as the automatic ones, also to keep somewhere else. The README says how to restore it."""
    if store.outside:
        return jsonify({'error': NOT_HERE, 'message': NOT_HERE}), 409
    with data_lock:                     # until it is open, no other copy can push it out
        name = make_backup(DATA_DIR, 'manual')
        return _download(os.path.join(DATA_DIR, BACKUP_FOLDER, name), name, 'application/gzip')


def sync_data():
    """Refresh the data from outside. The safety copy is made only once everything was read."""
    return store.sync(before_save=lambda: backup('sync'))


@app.route('/api/sync-notion', methods=['POST'])
def sync():
    try:
        data = sync_data()
        return jsonify({
            "success": True,
            "message": "Synced from Notion",
            "last_synced": data['last_synced'],
            "data": {k: len(data[k]) for k in ('incomes', 'expenses', 'transfers', 'categories', 'accounts')}
        }), 200
    except BackupError:
        raise
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        return jsonify({"error": str(e)}), 500


@app.route('/api/health', methods=['GET'])
def health_check():
    """Liveness only (nothing is asked outside). `notion_configured` says whether there is something to sync with."""
    return jsonify({'status': 'healthy', 'notion_configured': store.can_sync,
                    'auth_enabled': bool(APP_PASSWORD)}), 200

@app.route('/api/predictions', methods=['GET'])
def get_predictions():
    data = store.load_for_screens()
    monthly_expenses = {}
    monthly_incomes = {}
    
    for exp in data.get('expenses', []):
        dt = exp.get('date', '')[:7]
        if dt:
            monthly_expenses[dt] = monthly_expenses.get(dt, 0) + exp.get('amount', 0)
            
    for inc in data.get('incomes', []):
        dt = inc.get('date', '')[:7]
        if dt:
            monthly_incomes[dt] = monthly_incomes.get(dt, 0) + inc.get('amount', 0)
            
    avg_exp = sum(monthly_expenses.values()) / max(len(monthly_expenses), 1) if monthly_expenses else 0
    avg_inc = sum(monthly_incomes.values()) / max(len(monthly_incomes), 1) if monthly_incomes else 0
    
    return jsonify({
        'average_monthly_expense': avg_exp,
        'average_monthly_income': avg_inc,
        'projected_monthly_savings': avg_inc - avg_exp
    }), 200

@app.route('/api/update-expense-category', methods=['POST'])
def update_expense_category():
    data = request.json
    expense_id = data.get('expense_id')
    category_id = data.get('category_id')
    
    if not expense_id or not category_id or expense_id == 'undefined' or category_id == 'undefined':
        return jsonify({'success': False, 'message': 'Missing Notion Page ID! Please click "Sync Now" to load the latest Notion IDs first.'
                        if store.outside else 'Say which expense and which category.'}), 400
        
    dry = bool(data.get('dry_run'))
    if not dry:
        backup('category')
    try:
        done = store.categorize([(expense_id, category_id)], simulate=dry)
        if dry:
            return _simulated(done.steps)
        return jsonify({'success': True, 'message': 'Category updated successfully'}), 200
    except Exception as e:
        print(f"Failed to update expense category: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/api/update-expenses-batch', methods=['POST'])
def update_expenses_batch():
    data = request.json
    updates = data.get('updates', [])
    
    if not updates:
        return jsonify({'success': False, 'message': 'No updates provided'}), 400
        
    dry = bool(data.get('dry_run'))
    if not dry:
        backup('category')
    try:
        pairs = [(u.get('expense_id'), u.get('category_id')) for u in updates]
        done = store.categorize([p for p in pairs if all(p) and 'undefined' not in p], simulate=dry)
        if dry:
            return _simulated(done.steps)
        return jsonify({'success': True, 'message': f'Successfully categorized {len(updates)} expenses!'}), 200
    except Exception as e:
        print(f"Failed to batch update expense categories: {e}")
        return jsonify({'success': False, 'message': str(e)}), 500


# ================================================================ bank statement import (preview -> review -> commit)
def _cleanup_batches(max_age_h=24):
    cutoff = time.time() - max_age_h * 3600
    for fn in os.listdir(BATCH_FOLDER):
        p = os.path.join(BATCH_FOLDER, fn)
        try:
            if os.path.getmtime(p) < cutoff:
                os.remove(p)
        except OSError:
            pass


def _batch_path(batch_id):
    if not re.fullmatch(r'[0-9a-f]{12}', batch_id or ''):
        raise ValueError('invalid batch id')
    return os.path.join(BATCH_FOLDER, batch_id + '.json')


STAGE_FOLDER = os.path.join(DATA_DIR, 'staging')
os.makedirs(STAGE_FOLDER, exist_ok=True)
STAGE_MAX_FILES, STAGE_MAX_AGE_H = 30, 24 * 7


def stage_files(files):
    """Keep shared/uploaded statements on a 'shelf' until they are imported, so files arriving one by one
    (e.g. shared from three different bank apps) are analysed together. Same content is stored once."""
    n = 0
    for name, raw in files:
        if not raw:
            continue
        raw = as_csv(raw)
        sha = hashlib.sha1(raw).hexdigest()[:12]
        base = secure_filename(name) or 'statement.csv'
        path = os.path.join(STAGE_FOLDER, f'{sha}__{base}')
        if not any(f.startswith(sha + '__') for f in os.listdir(STAGE_FOLDER)):
            if len(os.listdir(STAGE_FOLDER)) >= STAGE_MAX_FILES:
                raise ValueError('Too many statements waiting - import or clear them first')
            with open(path, 'wb') as f:
                f.write(raw)
            n += 1
    return n


def list_staged():
    cutoff = time.time() - STAGE_MAX_AGE_H * 3600
    out = []
    for fn in sorted(os.listdir(STAGE_FOLDER)):
        path = os.path.join(STAGE_FOLDER, fn)
        if os.path.getmtime(path) < cutoff:
            os.remove(path)
            continue
        sha, _, name = fn.partition('__')
        out.append({'id': sha, 'name': name, 'path': path, 'mtime': os.path.getmtime(path), 'size': os.path.getsize(path)})
    return sorted(out, key=lambda x: x['mtime'])


SHELF = os.path.join(BATCH_FOLDER, 'shelf.json')      # it goes away on its own after a day, like the reviews


def _shelf():
    """What this review knows of the waiting files: {"chosen": {file id: account id}, "created": ids of accounts that the analysis
    created, "said": what the user answered about the transfers (ft/own.py)}."""
    try:
        with open(SHELF, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return {'chosen': {}, 'created': []}


def _save_shelf(shelf):
    with open(SHELF, 'w', encoding='utf-8') as f:
        json.dump(shelf, f)


def clear_staging(but=()):
    """`but`: ids of the files that stay, because nobody has said yet how to read them."""
    if os.path.exists(SHELF):
        os.remove(SHELF)
    for f in list_staged():
        if f['id'] in but:
            continue
        try:
            os.remove(f['path'])
        except OSError:
            pass


GAP_DAYS = 5


def _known_accounts():
    """Every account, with its type and its bank."""
    known = store.known_accounts()
    return by_name_of_bank() if known is None else Accounts(known)


def _with_statements():
    """Names of the accounts whose statements the app can read, bank by bank."""
    known = _known_accounts().known
    return [a.name for r in _readers().values() for a in known if a.reads(r) and not a.archived]


def coverage(data):
    """{account: last day we have}: from the statements themselves, or else the newest stored movement of the account."""
    out = store.covered()
    for bank in _with_statements():
        days = [r['date'][:10] for k in ('incomes', 'expenses', 'transfers') for r in data.get(k, [])
                if bank in (r.get('account'), r.get('from'), r.get('to'))]
        newest = max([d for d in days if d <= datetime.now().strftime('%Y-%m-%d')], default=None)
        if newest and newest > out.get(bank, ''):
            out[bank] = newest
    return out


def _first_categories():
    """An empty app gets the first set with its first statement: without categories nothing says where the money goes."""
    if store.can_manage and not store.example:
        data = store.load_for_screens()
        if not any(data[k] for k in ('categories', 'incomes', 'expenses', 'transfers')) and not data['archived']['categories']:
            store.arrange([{'id': None, **g} for g in groups.starter()['groups']], [])


def make_plan(refresh=True):
    staged = list_staged()
    if not staged:
        raise LookupError('No statements waiting')
    warning, refreshed = None, False
    if refresh and store.can_sync:
        try:
            sync_data()                 # duplicates are detected against fresh data
            refreshed = True
        except Exception as e:
            warning = f'Could not refresh from Notion first ({e}); duplicate detection uses the last synced data.'
    names, seen = {}, set()
    for f in staged:                    # unique display names even if two files share a name
        disp = f['name'] if f['name'] not in seen else f"{f['id'][:4]}_{f['name']}"
        seen.add(disp)
        names[disp] = f
    rules = store.rules()                   # before the copy: if they are damaged there is nothing to do
    backup('preview')
    with data_lock:
        _first_categories()
        rules, existing, known, shelf = store.rules(), store.load(), store.known_accounts(), _shelf()
        plan = build_plan([(d, open(f['path'], 'rb').read()) for d, f in names.items()], rules, existing, store.trades(),
                          store.seen_lines if store.keeps_lines else None,
                          accounts=None if known is None else Accounts(known), known_rows=store.known_rows if store.keeps_lines else None,
                          chosen={d: shelf['chosen'].get(f['id']) for d, f in names.items()}, formats=_taught(), said=shelf.get('said'))
        # kept even if nothing is imported: purchases seen today tell what a later sale cost
        needed = plan.pop('needed', [])
        created = store.save_analysis(plan.pop('trades'), plan.pop('shop_types'), accounts=needed)
        account_ids = None
        if known is not None:
            in_use = {a['account'] for a in needed}
            account_ids = {a.name: a.id for a in store.known_accounts()}
            store.forget_accounts([i for i in shelf['created'] if i not in {account_ids.get(n) for n in in_use}])
            _save_shelf(dict(shelf, created=list(dict.fromkeys(shelf['created'] + created))))
            account_ids = {a.name: a.id for a in store.known_accounts()}
    for item in plan['files'] + plan['errors'] + plan.get('unknown', []):
        item['id'] = names[item.get('of', item['file'])]['id']
    plan.update({'success': True, 'refreshed': refreshed, 'warning': warning,
                 'accounts': [a['account'] for a in store.load().get('accounts', [])],
                 'categories': sorted(c['category'] for c in existing.get('categories', []) if c.get('category'))})
    statement = plan.pop('statement', None)     # names and IBANs of other people: only for the review file, never in an answer
    if store.can_manage:
        openings = balance_check(plan, existing, store.starts())
        if openings:
            plan['openings'] = openings
    plan.pop('least', None)                     # it is already in the openings that need it
    known = coverage(existing)
    plan['gaps'] = []
    placed = [f for f in plan['files'] if f['from'] and f['file'] not in plan.get('unassigned', [])]
    for bank in dict.fromkeys(f['bank'] for f in placed):
        first = min(f['from'] for f in placed if f['bank'] == bank)
        last = known.get(bank)
        if last and (datetime.fromisoformat(first) - datetime.fromisoformat(last)).days > GAP_DAYS:
            plan['gaps'].append({'bank': bank, 'last': last, 'first': first})
    if not plan['summary']['new'] and not plan['summary']['to_confirm'] and not plan['errors'] and not plan.get('unassigned') and not plan.get('unknown'):
        store.mark_covered(plan['files'], statement)
        clear_staging()                 # nothing left to do with these files
    _cleanup_batches()
    private = {**({'statement': statement} if statement else {}), **({'account_ids': account_ids} if account_ids is not None else {})}
    with open(_batch_path(plan['batch_id']), 'w', encoding='utf-8') as f:
        json.dump({**plan, **private}, f, ensure_ascii=False)
    return plan


@app.route('/api/import/preview', methods=['POST'])
def import_preview():
    """Add the uploaded files (if any) to the shelf and analyse everything waiting there.
    No movement is saved here."""
    files = [(secure_filename(f.filename) or f.filename, f.read())
             for f in (request.files.getlist('files') or request.files.getlist('file')) if f and f.filename]
    if files or list_staged():
        backup('preview')               # analysing refreshes the local data and the investment ledger
    try:
        stage_files(files)
        plan = make_plan(refresh=request.form.get('refresh', '1') != '0')
    except LookupError:
        return jsonify({'success': False, 'message': 'No files uploaded'}), 400
    except Exception as e:
        import traceback
        print(traceback.format_exc())
        return jsonify({'success': False, 'message': f'Could not analyse the files: {e}'}), 500
    return jsonify(plan), 200


@app.route('/api/import/staged', methods=['GET'])
def import_staged():
    st = [] if store.example else list_staged()
    return jsonify({'count': len(st), 'files': [{'id': f['id'], 'name': f['name'], 'size': f['size']} for f in st]}), 200


@app.route('/api/import/unstage', methods=['POST'])
def import_unstage():
    fid = (request.get_json(silent=True) or {}).get('id', '')
    backup('preview')
    for f in list_staged():
        if f['id'] == fid:
            os.remove(f['path'])
    if not list_staged():
        return jsonify({'success': True, 'empty': True}), 200
    return jsonify(make_plan()), 200


@app.route('/api/import/assign', methods=['POST'])
def import_assign():
    """Say which account a waiting statement is of ({id: file, account: id}), and analyse everything again with that."""
    body = request.get_json(silent=True) or {}
    if store.known_accounts() is None:
        return _fail(NOT_BY_HAND, 409)
    if not any(f['id'] == body.get('id') for f in list_staged()):
        return _fail('This file is no longer waiting. Add it again.', 409)
    account = next((a for a in store.known_accounts() if a.id == body.get('account')), None)
    if not account or account.archived:
        return _fail('This account is archived or no longer exists. Choose another one.', 409)
    backup('preview')
    with data_lock:
        shelf = _shelf()
        _save_shelf(dict(shelf, chosen={**shelf['chosen'], body['id']: account.id}))
        plan = make_plan(refresh=False)
        mine = next((f for f in plan['files'] if f['id'] == body['id']), None)
        if not mine or mine['account'] != account.name:             # it cannot be of that one: forget the answer
            _save_shelf(dict(_shelf(), chosen=shelf['chosen']))
            why = f"it has the account number of '{mine['account']}'" if mine and mine['how'] == 'iban' else \
                f"'{account.name}' is not for statements of this bank. You can change it in Accounts"
            return _fail(f'Nothing was changed: {why}.', 409)
    return jsonify(plan), 200


@app.route('/api/import/own', methods=['POST'])
def import_own():
    """Is this money of the user? {"ids": the entries of a pair, "names": how the bank writes who it is, "mine": bool}, and everything is analysed again.
    With names, "yes" also remembers them as names of the user, as in Settings. {"nobody": true}: none of the people of the review is the user."""
    body = request.get_json(silent=True) or {}
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    try:
        ids, names, nobody = forms.ids(body.get('ids', []), 'movements'), forms.names(body.get('names') or []), body.get('nobody') is True
        if not nobody and (not isinstance(body.get('mine'), bool) or not (ids or names)):
            raise forms.FormError('Say whether it is yours.')
    except forms.FormError as ex:
        return _fail(str(ex))
    if not list_staged():
        return _fail('These files are no longer waiting. Add them again.', 409)
    backup('preview')
    with data_lock:
        shelf = _shelf()
        said = {**{k: [] for k in ('own', 'other', 'not_me')}, **shelf.get('said', {})}
        if nobody:
            said['nobody'] = True
        elif body['mine']:
            said.update(own=[*said['own'], *ids], other=[i for i in said['other'] if i not in ids])
            mine = store.rules_for_screens()['you']['names'] if names else []
            new = [n for n in names if norm(n) not in {norm(m) for m in mine}]
            if new:
                store.save_you([*mine, *new])
        else:
            said.update(other=[*said['other'], *ids], own=[i for i in said['own'] if i not in ids], not_me=[*said['not_me'], *names])
        _save_shelf(dict(shelf, said=said))
        return jsonify(make_plan(refresh=False)), 200


@app.route('/api/import/clear', methods=['POST'])
def import_clear():
    if store.can_manage and not store.example:
        with data_lock:
            store.forget_accounts(_shelf()['created'])          # the ones that only this review needed
    clear_staging()
    return jsonify({'success': True}), 200


def _is_statement(text):
    if find_reader(text):
        return True
    try:
        return store.formats() is not None and not layouts.look(text.encode('utf-8'))['problem']
    except ValueError:
        return False


@app.route('/share-target', methods=['GET', 'POST'])
def share_target():
    """Android share sheet -> this endpoint (declared in manifest.webmanifest). Stage the file(s), open the review."""
    if request.method == 'GET':
        return redirect('/#upload', 303)
    files = [(f.filename, f.read()) for f in request.files.getlist('files') if f and f.filename]
    text = (request.form.get('text') or '').strip()
    if not files and text and _is_statement(text):          # some apps share the CSV as plain text
        files = [('shared-text.csv', text.encode('utf-8'))]
    try:
        stage_files(files)
    except ValueError as e:
        return redirect('/?share_error=' + quote(str(e)) + '#upload', 303)
    return redirect('/?staged=1#upload', 303)


def _simulated(steps, code=200, **extra):
    found = changes(steps)
    return jsonify({'success': True, 'dry_run': True, 'message': 'Simulation only - nothing was saved.', 'changes': found,
                    'summary': {a: sum(1 for c in found if c['action'] == a) for a in ('create', 'update', 'archive', 'restore')},
                    **extra}), code


def _paid_with(account, text):
    """The card in the text of a top-up, if the bank of the account writes it."""
    known = _known_accounts().get(account)
    reader = known and _readers().get(known.bank)
    return reader.paid_with(text) if reader else None


def _to_remember(plan, overrides):
    """The answers marked "remember": (people, transfer hints). They count only for entries that are saved."""
    people, hints = [], []
    for eid, ov in overrides.items():
        e = next((x for x in plan['entries'] if x['id'] == eid), None) if ov.get('remember') else None
        if e and e.get('ask') and e.get('person') and e['kind'] in ('income', 'refund'):
            people.append((eid, norm(e['person']), e['kind']))
        elif e and e['kind'] == 'transfer' and not e.get('open'):
            src = (e.get('sources') or [{}])[0].get('bank')
            out = e['from'] == src
            hint = {'source': src, 'description': e['description'], 'direction': 'out' if out else 'in', 'account': e['to'] if out else e['from']}
            card = store.can_manage and _paid_with(src, e['description'])
            hints.append((eid, dict(hint, card=card) if card else hint))
    return people, hints


def _follow_renamed(plan, overrides):
    """A review names the accounts as they were when it was made. If one has another name now, it is still the same one.
    False if an account of its files is gone."""
    was, now = plan['account_ids'], {a.id: a.name for a in store.known_accounts()}
    if any(was.get(f['bank']) not in now for f in plan['files'] if f['account']):
        return False
    renamed = {old: now[i] for old, i in was.items() if i in now and now[i] != old}
    if not renamed:
        return True

    def fix(record, *keys):
        for k in keys:
            if isinstance(record.get(k), str):
                record[k] = renamed.get(record[k], record[k])
    statement = plan.get('statement') or {}
    for r in [*plan['files'], *statement.get('files', []), *statement.get('lines', [])]:
        fix(r, 'bank', 'account')
    for e in plan['entries']:
        fix(e, 'account', 'from', 'to')
        for s in e.get('sources', []):
            fix(s, 'bank')
    for t in (statement.get('trades') or {}).values():
        fix(t, 'account')
    for ov in overrides.values():
        fix(ov, 'account', 'from', 'to')
    for o in plan.get('openings', []):
        fix(o, 'account')
    fix(plan['learn_ibans'], *plan['learn_ibans'])
    return True


def _read_balances(plan, said):
    """{account: (its balance at the end of the statement or None, first day, last day)}, of the accounts that the review asked about and the answer says."""
    if not isinstance(said, dict):
        return {}
    return {o['account']: (None if said[o['account']] in (None, '') and o.get('least') is None else o['least'] if said[o['account']] in (None, '') else forms.amount(said[o['account']], f"balance of {o['account']}", zero=True, negative=True), o['from'], o['date'])
            for o in plan.get('openings', []) if o['account'] in said}


@app.route('/api/import/commit', methods=['POST'])
def import_commit():
    """Save a reviewed batch. Validates everything first; reports every failure.
    With `dry_run` it only says what would change."""
    body = request.get_json(silent=True) or {}
    dry = bool(body.get('dry_run'))
    try:
        with open(_batch_path(body.get('batch_id')), encoding='utf-8') as f:
            plan = json.load(f)
    except (OSError, ValueError):
        return jsonify({'success': False, 'message': 'This review session expired - upload the files again.'}), 410
    try:
        store.check_ready()
    except NotReady as ex:
        return jsonify({'success': False, 'message': str(ex)}), 503

    if plan.get('unassigned'):
        return jsonify({'success': False, 'message': f"Say which account {'this file is' if len(plan['unassigned']) == 1 else 'these files are'} of: {', '.join(plan['unassigned'])}."}), 400
    overrides = body.get('overrides') or {}
    skip = set(body.get('skip') or [])
    include_dups = set(body.get('include_duplicates') or [])

    with data_lock:
        if plan.get('account_ids') and not _follow_renamed(plan, overrides):
            return jsonify({'success': False, 'message': 'An account of this review no longer exists - upload the files again.'}), 410
        accounts = store.accounts()
        data = store.load()
        cat_ids, losses = category_ids(data), loss_category(data.get('categories', []))
        todo, problems, typed_costs = [], [], {}
        # a sale and its profit are one unit: leaving one out leaves both out
        skipped_groups = {e['group'] for e in plan['entries'] if e.get('group') and e['id'] in skip}
        entries = []
        for e in plan['entries']:
            entries.append(e)
            t = e.get('trade') or {}
            if t.get('role') != 'sale' or t.get('cost') is not None or e['group'] in skipped_groups \
                    or (e['status'] != 'new' and e['id'] not in include_dups):
                continue
            try:
                cost = round(float((overrides.get(e['id']) or {}).get('cost')), 2)
                if not 0 <= cost < 1e9:
                    raise ValueError
            except (TypeError, ValueError):
                problems.append({'id': e['id'], 'description': e['description'],
                                 'error': 'the purchase cost of these shares is unknown - add an older statement or type the cost'})
                continue
            typed_costs[t['id']] = cost
            result = gain_entry(e, cost, e['from'], losses)
            if result:
                entries.append(result)
        for e in entries:
            ov = overrides.get(e['id']) or {}
            for k in ('kind', 'account', 'from', 'to'):
                if not e.get('trade') and k in ov and ov[k] not in (None, ''):
                    e[k] = ov[k]
            if ov.get('note') and not e.get('trade'):
                e['note'] = str(ov['note'])
            if 'category' in ov and not e.get('trade'):
                e['category'] = ov['category'] or None
            if e['status'] == 'duplicate' and e['id'] not in include_dups:
                continue
            if e['id'] in skip or e.get('group') in skipped_groups:
                continue
            if e.get('ask') and e.get('needs_input') and not ov.get('kind'):
                problems.append({'id': e['id'], 'description': e['description'], 'error': 'say whether it is income or someone paying you back'})
                continue
            if e['kind'] == 'refund' and cat_ids and e.get('category') not in cat_ids and (e.get('category') or not store.can_manage):
                problems.append({'id': e['id'], 'description': e['description'], 'error': 'choose which category this money goes back to'})
                continue
            if store.can_manage and e['kind'] == 'expense' and e.get('category') and not e.get('trade') and e['category'] not in cat_ids:
                problems.append({'id': e['id'], 'description': e['description'],
                                 'error': f"the category '{e['category']}' was renamed or archived - choose it again"})
                continue
            if e['kind'] not in ('expense', 'income', 'refund', 'transfer'):
                problems.append({'id': e['id'], 'description': e['description'], 'error': f"unknown kind {e['kind']}"})
                continue
            if e['kind'] == 'transfer':
                if e['from'] == e['to'] and e['from']:
                    problems.append({'id': e['id'], 'description': e['description'], 'error': 'origin and destination are the same account'})
                    continue
                # the other half is of a bank that is not here yet: it waits for it, and counts as neither spending nor income
                away = [k for k in ('from', 'to') if e[k] == ELSEWHERE and ELSEWHERE not in accounts] if store.can_manage and not e.get('trade') else []
                if len(away) == 1:
                    e[away[0]], e['open'] = None, True
                names = [e[k] for k in ('from', 'to') if k not in away[:1]]
                if not all(names):
                    problems.append({'id': e['id'], 'description': e['description'], 'error': 'choose origin and destination account'})
                    continue
            else:
                if e['kind'] != 'transfer' and not e.get('account'):
                    e['account'] = (e.get('sources') or [{}])[0].get('bank')
                names = [e['account']]
            bad = [n for n in names if n not in accounts]
            if bad:
                problems.append({'id': e['id'], 'description': e['description'], 'error': f"account '{bad[0]}' does not exist"})
                continue
            todo.append(e)
        if problems:
            return jsonify({'success': False, 'message': f'{len(problems)} entries need your attention - nothing was {"pushed" if store.outside else "saved"}.',
                            'problems': problems}), 400

        first = store.can_manage and not dry and not any(data[k] for k in ('incomes', 'expenses', 'transfers'))
        if not dry:
            backup('import')
        units = {}
        for e in todo:
            units.setdefault(e.get('group') or e['id'], []).append(e)
        people, hints = _to_remember(plan, overrides)
        if not dry and store.can_manage and not store.rules_for_screens()['you']['names']:
            # a name that moved money between your banks more than once is yours
            mine = owner(plan.get('joined', []))
            if mine:
                store.save_you(mine)
        try:
            balances = _read_balances(plan, body.get('balances'))
        except forms.FormError as ex:
            return _fail(str(ex))
        done = store.commit_import(ReviewedImport(plan=plan, units=list(units.values()), accounts=accounts,
                                                  retire_for=set(body.get('repairs') or []) | {r['entry_id'] for r in plan['repairs'] if r.get('half')}, costs=typed_costs,
                                                  people=people, hints=hints, balances=balances), simulate=dry)
        if first and done.saved and store.setup() is None:         # somebody who went straight to the first statement
            store.save_setup(NEW_SETUP)
        if not dry:
            try:
                os.remove(_batch_path(plan['batch_id']))
            except OSError:
                pass

    failed = done.failed
    if not failed and not dry:
        clear_staging(but={f['id'] for f in plan.get('unknown', [])})      # on partial failure keep the files so you can retry the failed rows
    if dry:
        return _simulated(done.steps, 207 if failed else 200, success=not failed, failed=failed, retired=done.retired)
    n = len(done.saved)
    msg = 'Nothing new to add' if not n and not failed and store.can_manage else f"Pushed {n} new transactions to Notion" if store.outside else f"Imported {n} movement{'' if n == 1 else 's'}"
    if failed:
        msg += f" - {len(failed)} FAILED (see details)"
    return jsonify({'success': not failed, 'message': msg, 'pushed': len(done.saved), 'failed': failed,
                    'retired': done.retired, 'action_id': done.action_id,
                    **({'first': True} if first and done.saved else {}), **({'waiting': True} if plan.get('unknown') else {})}), (200 if not failed else 207)


# ================================================================ teaching a bank: which column of its CSV is each thing
def _staged_file(file_id):
    found = next((f for f in list_staged() if f['id'] == file_id), None)
    if not found:
        raise Refused('This file is no longer waiting. Add it again.')
    with open(found['path'], 'rb') as f:
        return f.read()


def _layout(layout_id):
    """(its format, the layout) of one that is in use."""
    for f in store.formats():
        for l in f['layouts']:
            if l['id'] == layout_id and not f['removed']:
                return f, l
    raise Refused('This way of reading files no longer exists. Reload the page.')


def _look(body):
    """How a file is read with what the user says: a waiting file ("file"), a saved layout ("layout"), or that file with that layout."""
    asked, f, l = body.get('asked'), None, None
    if body.get('layout'):
        f, l = _layout(body['layout'])
    if not body.get('file'):
        if not l:
            raise forms.FormError('Say which file.')
        spec = layouts.change(l['spec'], asked) if asked else l['spec']
        names = spec['header'] or [''] * len(spec['kinds'])
        return f, {'spec': spec, 'doubts': [], 'problem': '', 'saved': True, 'asked': layouts.said(spec),
                   'columns': [{'name': n[:60] or f'Column {i}', 'sample': ''} for i, n in enumerate(names, 1)]}
    raw = _staged_file(body['file'])
    if l and asked is None:
        found = layouts.Formats([f]).find(raw)
        asked = layouts.said(l['spec'], found and found.header_line)
    return f, dict(layouts.look(raw, asked), asked=asked or {})


def _teaching(run):
    """Common to the routes of this part: only with the app's own database, and every mistake with its message."""
    if store.formats() is None:
        return _fail("Reading the files of other banks needs the app's own database. The README says how to change to it.", 409)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _fail('The form is empty.')
    try:
        with data_lock:
            return jsonify(dict(run(body), success=True)), 200
    except Refused as ex:
        return _fail(str(ex), 409)
    except ValueError as ex:                # a form that is not complete, or a file that is not a table
        return _fail(str(ex))


@app.route('/api/formats/look', methods=['POST'])
def look_at_file():
    """What the app understands of a file, and what it has to ask. It saves nothing."""
    def run(body):
        f, seen = _look(body)
        spec = seen.pop('spec')
        return dict(seen, now={k: spec[k] for k in ('delimiter', 'columns', 'dates', 'decimal', 'invert', 'fee_extra', 'totals')},
                    format=f and {'key': f['key'], 'name': f['name']})
    return _teaching(run)


@app.route('/api/formats/save', methods=['POST'])
def save_format():
    """Remember how to read the files like this one: {"file" and/or "layout", "asked", "name", "format": key if it is a bank that you already have}.
    With only "format" and "name" it is renamed. Nothing that was imported changes."""
    def run(body):
        name = forms.name(body.get('name'))
        key = body.get('format') and _read_id(body['format'], 'bank')
        if not body.get('file') and not body.get('layout'):
            backup('format')
            store.rename_format(_read_id(key, 'bank'), name)
            return {'format': key, 'formats': _all_formats()}
        _, seen = _look(body)
        if seen['problem']:
            raise forms.FormError(seen['problem'])
        if seen['doubts']:
            raise forms.FormError('Answer the question first: ' + seen['doubts'][0]['question'])
        backup('format')
        key = store.save_format(name, layouts.signature(seen['spec']), seen['spec'], key=key or None, layout=body.get('layout') or None)
        return {'format': key, 'formats': _all_formats()}
    return _teaching(run)


@app.route('/api/formats/archive', methods=['POST'])
def archive_format():
    def run(body):
        if not isinstance(body.get('archived'), bool):
            raise forms.FormError('Say whether to remove it or to bring it back.')
        backup('format')
        store.archive_format(_read_id(body.get('id'), 'bank'), body['archived'])
        return {'formats': _all_formats()}
    return _teaching(run)


# ================================================================ clean-up, edits and undo
def _fail(message, code=400):
    return jsonify({'success': False, 'message': message}), code


@app.route('/api/cleanup', methods=['GET'])
def cleanup_list():
    """Old incomes that may be refunds or people paying you back. Read-only."""
    with data_lock:
        data = store.load()
        items = candidates(data, reviewed_ids(store.history()))
    return jsonify({'items': items, 'total': round(sum(i['amount'] for i in items), 2),
                    'categories': sorted(c['category'] for c in data.get('categories', []) if c.get('category'))}), 200


@app.route('/api/cleanup/decide', methods=['POST'])
def cleanup_decide():
    """One stored income: keep it as income (local note only) or turn it into money back in a category."""
    body = request.get_json(silent=True) or {}
    dry = bool(body.get('dry_run'))
    with data_lock:
        data = store.load()
        inc = find(data, 'incomes', body.get('id'))
        if not inc:
            return _fail(f'This movement is no longer there - {TRY_AGAIN}.', 404)
        if body.get('decision') == 'income':
            if not dry:
                backup('cleanup')
            done = store.confirm_income(inc['id'], simulate=dry)
            if dry:
                return _simulated([])
            return jsonify({'success': True, 'action_id': done.action_id}), 200
        if body.get('decision') != 'refund':
            return _fail('Say whether it is income or money back.')
        cat_ids = category_ids(data)
        if body.get('category') not in cat_ids:
            return _fail('Choose which category this money goes back to.')
        if not dry:
            backup('cleanup')
        try:
            store.check_ready()
            if inc.get('account') not in {a['account'] for a in data.get('accounts', []) if a.get('id')}:
                return _fail(f"Account '{inc.get('account')}' was not found - {TRY_AGAIN}.")
            shop = is_shop(inc['income'], Memory(data.get('expenses', []), set(cat_ids)))
            e = {'kind': 'refund', 'ask': not shop, 'description': inc['income'], 'amount': inc['amount'],
                 'date': inc['date'][:10], 'account': inc['account'], 'category': body['category']}
        except Exception as ex:
            print(f'clean-up failed: {ex}')
            return _fail(f'Nothing was changed: {ex}', 502)
        try:
            done = store.replace_income(inc['id'], e, simulate=dry)
        except HalfDone as ex:
            return _fail(f'Half done: {ex}', 502)
        except StorageError as ex:
            print(f'clean-up failed: {ex}')
            return _fail(f'Nothing was changed: {ex}', 502)
    if dry:
        return _simulated(done.steps)
    return jsonify({'success': True, 'action_id': done.action_id}), 200


@app.route('/api/transactions/edit', methods=['POST'])
def edit_transaction():
    """Change the category and/or your own note of a stored movement."""
    body = request.get_json(silent=True) or {}
    dry = bool(body.get('dry_run'))
    section = body.get('section')
    if section not in TEXT_FIELD:
        return _fail('Only incomes and expenses can be edited here.')
    with data_lock:
        data = store.load()
        rec = find(data, section, body.get('id'))
        if not rec:
            return _fail(f'This movement is no longer there - {TRY_AGAIN}.', 404)
        cat_ids = category_ids(data)
        after = {}
        if 'note' in body:
            after['text'] = with_note(rec[TEXT_FIELD[section]], str(body['note'] or ''))
        if section == 'expenses' and 'category' in body:
            if body['category'] not in cat_ids:
                return _fail('Unknown category.')
            after['category'] = body['category']
        before = get_fields(section, rec, after)
        after = {k: v for k, v in after.items() if v != before[k]}
        if not after:
            if dry:
                return _simulated([])
            return jsonify({'success': True, 'record': rec, 'action_id': None}), 200
        if not dry:
            backup('edit')
        try:
            done = store.edit(section, rec['id'], after, simulate=dry)
        except StorageError as ex:
            return _fail(f'Nothing was changed: {ex}', 502)
    if dry:
        return _simulated(done.steps)
    return jsonify({'success': True, 'record': done.record, 'action_id': done.action_id}), 200


# ================================================================ by hand: movements, categories and accounts
NOT_BY_HAND = 'Your movements, categories and accounts are in Notion: add, change or remove them there, and sync.'


def _by_hand(kind, what, read, run, needed=False):
    """The way of every change made by hand. `read(body)` checks the form and gives what it asks for, with a FormError if
    something is wrong. `run(asked, request, body, dry)` does it, with the data lock taken and the safety copy made.
    A form that was already saved gets the same answer again, and changes nothing."""
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _fail('The form is empty.')
    dry = bool(body.get('dry_run'))
    try:
        asked = read(body)
        sent = None if dry else forms.request(body, what, asked, needed)
        with data_lock:
            again = sent and store.already_done(sent)
            if again:
                return jsonify({'success': True, 'repeated': True, 'action_id': again.action_id, 'record': again.record}), 200
            # said before the copy: a form with a mistake is not a change
            done = run(asked, None, body, True)
            if dry:
                return _simulated(done.steps)
            if done.steps:
                backup(kind)
                done = run(asked, sent, body, False)
    except forms.FormError as ex:
        return _fail(str(ex))
    except NeedsConfirmation as ex:
        return jsonify({'success': False, 'confirm': True, 'message': str(ex)}), 409
    except Refused as ex:
        return _fail(str(ex)[:1].upper() + str(ex)[1:], 409)
    return jsonify({'success': True, 'action_id': done.action_id, 'record': done.record}), 200


def _read_id(value, what):
    if not isinstance(value, str) or not value:
        raise forms.FormError(f'Choose the {what}.')
    return value


def _read_movement(body):
    kind = body.get('kind')
    if kind not in forms.KINDS:
        raise forms.FormError('Say whether it is spending, income, money back or a transfer.')
    asked = {'kind': kind, 'amount': forms.amount(body.get('amount')), 'date': forms.day(body.get('date')),
             'text': forms.text(body.get('text')), 'note': forms.note(body.get('note'))}
    if kind == 'transfer':
        asked.update({'from': _read_id(body.get('from'), 'account the money leaves'), 'to': _read_id(body.get('to'), 'account the money goes to')})
        if asked['from'] == asked['to']:
            raise forms.FormError('The money leaves and enters the same account. Choose two different ones.')
        return asked
    asked['account'] = _read_id(body.get('account'), 'account')
    if kind == 'refund' or (kind == 'expense' and body.get('category')):
        asked['category'] = _read_id(body.get('category'), 'category this money goes back to' if kind == 'refund' else 'category')
    return asked


def _add_movement(asked, sent, body, dry):
    data = store.load()
    accounts = {a['id']: a['account'] for a in data['accounts']}
    names = {i: n for n, i in category_ids(data).items()}
    entry = {k: asked[k] for k in ('kind', 'amount', 'date', 'note')}
    for k in ('account', 'from', 'to'):
        if k in asked:
            if asked[k] not in accounts:
                raise Refused('This account is archived or no longer exists. Choose another one.')
            entry[k] = accounts[asked[k]]
    if 'category' in asked:
        if asked['category'] not in names:
            raise Refused('This category is archived or no longer exists. Choose another one.')
        entry['category'] = names[asked['category']]
    entry['description'] = asked['text'] or entry.get('category') or {'income': 'Income', 'transfer': 'Transfer'}.get(asked['kind'], 'Expense')
    return store.add(entry, sent, simulate=dry)


@app.route('/api/transactions/add', methods=['POST'])
def add_transaction():
    """A movement typed by hand. Accounts and categories go by id."""
    return _by_hand('add', 'add', _read_movement, _add_movement, needed=True)


@app.route('/api/transactions/remove', methods=['POST'])
def remove_transaction():
    """Archive a movement. If others have to go with it, it answers `confirm` until the request says `sure`."""
    def read(body):
        if body.get('section') not in ('expenses', 'incomes', 'transfers'):
            raise forms.FormError('Say which movement.')
        return {'section': body['section'], 'id': _read_id(body.get('id'), 'movement')}

    def run(asked, sent, body, dry):
        if not find(store.load(), asked['section'], asked['id']):
            raise Refused(f'This movement is no longer there - {TRY_AGAIN}.')
        return store.remove(asked['section'], asked['id'], sent, sure=body.get('sure') is True, simulate=dry)
    return _by_hand('remove', 'remove', read, run)


@app.route('/api/transactions/complete', methods=['POST'])
def complete_transaction():
    """Say which account was the other side of a transfer that only has one: {"id", "account"}."""
    return _by_hand('edit', 'complete', lambda b: {'id': _read_id(b.get('id'), 'movement'), 'account': _read_id(b.get('account'), 'account')},
                    lambda a, sent, body, dry: store.complete_transfer(a['id'], a['account'], sent, simulate=dry))


@app.route('/api/transactions/place', methods=['POST'])
def place_transactions():
    """The same for many: {"ids", "account"}, or {"ids", "name"} for an account that is not here yet. "value": what that account is worth today, if it is said."""
    def read(body):
        asked = {'ids': forms.ids(body.get('ids'), 'transfers'), 'account': body.get('account') and _read_id(body['account'], 'account'),
                 'value': None if body.get('value') in (None, '') else forms.amount(body['value'], 'value', zero=True)}
        if not asked['ids']:
            raise forms.FormError('Tick at least one.')
        asked['name'] = '' if asked['account'] else forms.name(body.get('name'))
        asked['day'] = datetime.now().strftime('%Y-%m-%d')
        return asked

    def run(asked, sent, body, dry):
        there = {t['id'] for t in store.load()['transfers']}
        if not there.issuperset(asked['ids']):
            raise Refused(f'Some of these transfers are no longer there - {TRY_AGAIN}.')
        return store.place_transfers(asked['ids'], asked['account'], asked['name'], asked['value'], asked['day'], sent, simulate=dry)
    return _by_hand('edit', 'place', read, run)


@app.route('/api/categories/save', methods=['POST'])
def save_category():
    """Create a category (without `id`) or change it: name, and if they are given, `group` (id or null), `color` and `icon`."""
    def read(body):
        about = forms.look(body)
        if 'group' in body:                 # what a form does not say stays as it is
            about['group_id'] = _read_id(body['group'], 'group') if body['group'] else None
        return {'id': body.get('id') and _read_id(body['id'], 'category'), 'name': forms.name(body.get('name')), **({'about': about} if about else {})}
    return _by_hand('category', 'category', read, lambda a, sent, body, dry: store.save_category(a['id'], a['name'], sent, simulate=dry, about=a.get('about')))


# ================================================================ groups of categories
def _budget(value):
    return None if value in (None, '') else forms.amount(value, 'budget', zero=True) or None


@app.route('/api/groups/save', methods=['POST'])
def save_group():
    """Create a group (without `id`) or change it: `name`, `color`, `icon`, `budget` (null = the sum of its categories) and `categories`, their ids in order."""
    def read(body):
        asked = {'id': body.get('id') and _read_id(body['id'], 'group'), 'name': forms.name(body.get('name')), **forms.look(body)}
        if 'budget' in body:
            asked['budget'] = _budget(body['budget'])
        if 'categories' in body:
            asked['categories'] = forms.ids(body['categories'], 'categories')
        return asked
    return _by_hand('group', 'group', read, lambda a, sent, body, dry: store.save_group(a['id'], {k: v for k, v in a.items() if k != 'id'}, sent, simulate=dry))


@app.route('/api/groups/remove', methods=['POST'])
def remove_group():
    """Its categories stay, without a group."""
    return _by_hand('group', 'remove group', lambda b: {'id': _read_id(b.get('id'), 'group')}, lambda a, sent, body, dry: store.remove_group(a['id'], sent, simulate=dry))


@app.route('/api/groups/budgets', methods=['POST'])
def save_group_budgets():
    """{"budgets": {group id: amount or null}}"""
    def read(body):
        if not isinstance(body.get('budgets'), dict):
            raise forms.FormError('Say the budget of each group.')
        return {'budgets': {k: _budget(v) for k, v in body['budgets'].items()}}
    return _by_hand('group', 'group budgets', read, lambda a, sent, body, dry: store.save_group_budgets(a['budgets'], sent, simulate=dry))


def _read_category(c):
    if not isinstance(c, dict):
        raise forms.FormError('Say which categories.')
    return {'id': _read_id(c['id'], 'category')} if c.get('id') else {'name': forms.name(c.get('name')), **forms.look(c)}


@app.route('/api/groups/arrange', methods=['POST'])
def arrange_groups():
    """Every group and category in its place, in one change. {"groups": [{"id" (not in a new one), "name", "color", "icon", "categories": [{"id"} or a new
    one {"name", "color", "icon"}]}], "loose": the categories without a group, "removed": [ids of groups]}."""
    def read(body):
        lists = body.get('groups'), body.get('loose')
        if not all(isinstance(x, list) for x in lists) or not all(isinstance(g, dict) and isinstance(g.get('categories'), list) for g in lists[0]):
            raise forms.FormError('Say where each category goes.')
        return {'groups': [{'id': g.get('id') and _read_id(g['id'], 'group'), 'name': forms.name(g.get('name')), **forms.look(g),
                            'categories': [_read_category(c) for c in g['categories']]} for g in lists[0]],
                'loose': [_read_category(c) for c in lists[1]], 'removed': forms.ids(body.get('removed', []), 'groups')}
    return _by_hand('group', 'arrange', read, lambda a, sent, body, dry: store.arrange(a['groups'], a['loose'], a['removed'], sent, simulate=dry))


@app.route('/api/groups/suggest', methods=['GET'])
def suggest_groups():
    """Where to start, in the way that `arrange` wants it. Nothing is saved: it is only a proposal."""
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    with data_lock:
        have = store.load()['categories']
    return jsonify(dict(groups.suggest(have) if have else groups.starter(), new=not have)), 200


@app.route('/api/categories/shops', methods=['GET'])
def category_shops():
    """The spending of a category (`id`) by shop, to divide it."""
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    try:
        with data_lock:
            return jsonify({'shops': store.shops(request.args.get('id', ''))}), 200
    except Refused as ex:
        return _fail(str(ex), 409)


@app.route('/api/categories/move', methods=['POST'])
def move_expenses():
    """Take movements of a category to another one, in one change: {"from": id, or null for what has no category, "ids": [...], "to": id or "new": {"name", "group", "color", "icon"},
    "rules": texts that go there from now on}."""
    def read(body):
        asked = {'from': None if body.get('from', '') is None else _read_id(body.get('from'), 'category'), 'ids': forms.ids(body.get('ids'), 'movements')}
        if not asked['ids']:
            raise forms.FormError('Choose what to move.')
        new = body.get('new')
        if new is not None and not isinstance(new, dict):
            raise forms.FormError('Say which category.')
        asked['to'] = {'name': forms.name(new.get('name')), **forms.look(new), **({'group_id': _read_id(new['group'], 'group')} if new.get('group') else {})} if new else \
            {'id': _read_id(body.get('to'), 'category they go to')}
        asked['rules'] = [forms.text(t, forms.RULE_MAX) for t in forms.ids(body.get('rules', []), 'rules')]
        if any(len(norm(t)) < 2 for t in asked['rules']):
            raise forms.FormError('Write the text to look for: two letters or digits at least.')
        return asked
    return _by_hand('category', 'move', read, lambda a, sent, body, dry: store.move_expenses(a['ids'], a['from'], a['to'], a['rules'], sent, simulate=dry))


@app.route('/api/accounts/save', methods=['POST'])
def save_account():
    """Create an account (without `id`), or change it: name, type, opening balance, bank, IBAN, cards and the account that pays."""
    def read(body):
        kind = body.get('type')
        if kind not in forms.ACCOUNT_TYPES:
            raise forms.FormError('Choose the type of account.')
        opening = body.get('opening_balance')
        asked = {'id': body.get('id') and _read_id(body['id'], 'account'), 'name': forms.name(body.get('name')), 'type': kind,
                 'opening_balance': 0.0 if opening in (None, '') else forms.amount(opening, 'opening balance', zero=True, negative=True)}
        for field, what in (('bank', 'bank'), ('cash', 'account that pays')):       # what a form does not say stays as it is
            if field in body:
                asked[field] = _read_id(body[field], what) if body[field] else None
        for field, check in (('ibans', forms.iban), ('cards', forms.card)):
            if field in body:
                asked[field] = forms.several(body[field], check)
        return asked
    return _by_hand('account', 'account', read, lambda a, sent, body, dry: store.save_account(
        a['id'], {k: v for k, v in a.items() if k != 'id'}, sent, simulate=dry))


@app.route('/api/accounts/balance', methods=['POST'])
def set_balance():
    """What the bank says that an account had at the end of a day: {"id", "amount", "date"}."""
    return _by_hand('account', 'balance', lambda b: {'id': _read_id(b.get('id'), 'account'), 'amount': forms.amount(b.get('amount'), 'balance', zero=True, negative=True),
                                                     'date': forms.day(b.get('date'))},
                    lambda a, sent, body, dry: store.set_balance(a['id'], a['amount'], a['date'], sent, simulate=dry))


def _archive(section, kind):
    def read(body):
        if not isinstance(body.get('archived'), bool):
            raise forms.FormError('Say whether to archive it or to bring it back.')
        return {'id': _read_id(body.get('id'), kind), 'archived': body['archived']}
    return _by_hand(kind, f'archive {kind}', read, lambda a, sent, body, dry: store.archive(
        section, a['id'], a['archived'], sent, sure=body.get('sure') is True, simulate=dry))


@app.route('/api/categories/archive', methods=['POST'])
def archive_category():
    return _archive('categories', 'category')


@app.route('/api/accounts/archive', methods=['POST'])
def archive_account():
    return _archive('accounts', 'account')


# ================================================================ the first start
NEW_SETUP = {'steps': {}, 'other': [], 'closed': False}
SETUP_STEPS = ('name', 'banks', 'categories')


def _setup(data=None):
    """What the page needs to guide somebody who is starting, or None: who already has data, or closed it, sees none of this."""
    if store.example:
        return {'example': True}
    now, data = store.setup(), data or store.load()
    empty = not any(data[k] for k in ('incomes', 'expenses', 'transfers'))
    if not empty and (now is None or now['closed']):
        return None
    now = {**NEW_SETUP, **(now or {})}
    return {**now, 'example': False, 'empty': empty, 'can_example': store.is_untouched, 'names': store.rules_for_screens()['you']['names'],
            'banks': list(dict.fromkeys(a['bank'] for a in data['accounts'] if a['bank'] in READERS))}


def _setup_step(step, body):
    """Do what a step says. Everything can be skipped, repeated and changed later in Settings."""
    now = store.load_for_screens()
    if step == 'name':
        names, mine = forms.names(body.get('names')), store.rules_for_screens()['you']['names']
        if not names:
            raise forms.FormError('Write your name, or skip this step.')
        store.save_you(names if mine != names else mine)
    elif step == 'categories':
        if not now['categories']:
            first = groups.starter()
            store.arrange([{'id': None, **g} for g in first['groups']], [])
    else:
        banks, others = forms.ids(body.get('banks', []), 'banks'), forms.several(body.get('other'), forms.name)
        ibans = {k: forms.several(v, forms.iban) for k, v in (body.get('ibans') or {}).items() if k in banks}
        if not banks and not others:
            raise forms.FormError('Choose a bank, or skip this step.')
        if any(b not in READERS for b in banks):
            raise forms.FormError('The app does not know this bank. Write it under “Another one”.')
        for key in banks:
            have = next((a for a in now['accounts'] if a['bank'] == key and a['type'] not in SET_ASIDE), None)
            away = next((a for a in now['archived']['accounts'] if a.get('bank') == key and a.get('type') not in SET_ASIDE), None)
            if not have and away:
                store.archive('accounts', away['id'], False)
                have = dict(away, identifiers=[])
            written = [i['value'] for i in (have or {}).get('identifiers', []) if i['kind'] == 'iban']
            if not have or set(ibans.get(key, written)) != set(written):
                store.save_account(have and have['id'], {'name': have['account'] if have else READERS[key].name, 'type': have['type'] if have else 'checking', 'bank': key,
                                                         'opening_balance': have.get('initialAmount', 0.0) if have else 0.0, 'ibans': ibans.get(key, written)})
        used = {r.get(k) for s in ('incomes', 'expenses', 'transfers') for r in now[s] for k in ('account', 'from', 'to')}
        for a in now['accounts']:                   # one that was chosen by mistake, and has nothing
            if a['bank'] in READERS and a['bank'] not in banks and a['account'] not in used and not a['initialAmount']:
                store.archive('accounts', a['id'], True)
        return {'other': others}
    return {}


@app.route('/api/setup', methods=['POST'])
def save_setup():
    """One of the first steps: {"step": "name" | "banks" | "categories", and what it asks, or "skip": true}. {"closed": true}: do not guide me any more."""
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    body = request.get_json(silent=True)
    if not isinstance(body, dict) or not (body.get('closed') is True or body.get('step') in SETUP_STEPS):
        return _fail('The form is not valid.')
    try:
        with data_lock:
            now, more = {**NEW_SETUP, **(store.setup() or {})}, {}
            if body.get('step') and not body.get('skip'):
                backup('setup')
                more = _setup_step(body['step'], body)
            if body.get('step'):
                was = now['steps'].get(body['step'])
                now = {**now, **more, 'steps': {**now['steps'], body['step']: was if body.get('skip') and was == 'done' else 'skipped' if body.get('skip') else 'done'}}
            store.save_setup(dict(now, closed=body.get('closed') is True))
            return jsonify({'success': True, 'setup': _setup()}), 200
    except forms.FormError as ex:
        return _fail(str(ex))
    except Refused as ex:
        return _fail(str(ex)[:1].upper() + str(ex)[1:], 409)


@app.route('/api/example/<what>', methods=['POST'])
def show_example(what):
    """`start` shows an invented person, only if there is nothing here yet. `end` deletes it, with whatever was changed in it."""
    if what not in ('start', 'end'):
        return _fail('Not found.', 404)
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    try:
        with data_lock:
            if what == 'start':
                store.start_example(lambda empty: example.fill(empty, datetime.now().date()))
            else:
                store.end_example()
    except Refused as ex:
        return _fail(str(ex), 409)
    return jsonify({'success': True}), 200


# ================================================================ rules, people and what was learned
def _read_rule(body):
    """What the form of a rule says. Accounts and categories go by id. One that came from rules.json only has its text and its account."""
    asked = {'text': forms.text(body.get('text'), forms.RULE_MAX), 'to': body.get('to') and _read_id(body['to'], 'account')}
    if body.get('fixed'):
        if not asked['text']:
            raise forms.FormError('Write the text to look for.')
        return asked
    if body.get('result') not in ('expense', 'income', 'refund', 'transfer'):
        raise forms.FormError('Say what it is: spending, income, money back or a transfer.')
    if body.get('match', 'contains') not in ('contains', 'prefix', 'exact'):
        raise forms.FormError('Say how the text has to be.')
    if len(norm(asked['text'])) < 2:
        raise forms.FormError('Write the text to look for: two letters or digits at least.')
    if body.get('direction') not in (None, '', 'in', 'out'):
        raise forms.FormError('Say whether the money goes out or comes in.')
    asked.update(result=body['result'], match=body.get('match', 'contains'), direction=body.get('direction') or None)
    for k in ('account', 'category'):
        asked[k] = _read_id(body[k], k) if body.get(k) else None
    if asked['result'] == 'transfer':
        _read_id(asked['to'], 'other account of the transfer')
    if asked['result'] == 'refund':
        _read_id(asked['category'], 'category this money goes back to')
    return asked


def _rule_id(body):
    return {'id': _read_id(body.get('id'), 'rule')}


@app.route('/api/rules', methods=['GET'])
def get_rules():
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    with data_lock:
        return jsonify(store.rules_for_screens()), 200


@app.route('/api/rules/preview', methods=['POST'])
def preview_rule():
    """Which movements a rule fits, and what it would say of them. It saves nothing."""
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    body = request.get_json(silent=True)
    if not isinstance(body, dict):
        return _fail('The form is empty.')
    try:
        return jsonify(dict(store.preview_rule(body.get('id') and _read_id(body['id'], 'rule'), _read_rule(dict(body, fixed=None))), success=True)), 200
    except forms.FormError as ex:
        return _fail(str(ex))
    except Refused as ex:
        return _fail(str(ex), 409)


@app.route('/api/rules/save', methods=['POST'])
def save_rule():
    """Create a rule (without `id`) or change it. With `fill`, older spending without a category that it fits gets its category."""
    return _by_hand('rules', 'rule', lambda b: {'id': b.get('id') and _read_id(b['id'], 'rule'), 'fill': b.get('fill') is True, **_read_rule(b)},
                    lambda a, sent, body, dry: store.save_rule(a['id'], {k: v for k, v in a.items() if k not in ('id', 'fill')}, sent, fill=a['fill'], simulate=dry))


@app.route('/api/rules/switch', methods=['POST'])
def switch_rule():
    def read(body):
        if not isinstance(body.get('enabled'), bool):
            raise forms.FormError('Say whether to turn it on or off.')
        return {**_rule_id(body), 'enabled': body['enabled']}
    return _by_hand('rules', 'switch rule', read, lambda a, sent, body, dry: store.switch_rule(a['id'], a['enabled'], sent, simulate=dry))


@app.route('/api/rules/remove', methods=['POST'])
def remove_rule():
    return _by_hand('rules', 'remove rule', _rule_id, lambda a, sent, body, dry: store.remove_rule(a['id'], sent, simulate=dry))


@app.route('/api/rules/order', methods=['POST'])
def order_rules():
    def read(body):
        ids = body.get('ids')
        if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
            raise forms.FormError('Say the order of the rules.')
        return {'ids': ids}
    return _by_hand('rules', 'order rules', read, lambda a, sent, body, dry: store.order_rules(a['ids'], sent, simulate=dry))


@app.route('/api/rules/you', methods=['POST'])
def save_you():
    """How the banks write your name, and two settings of how statements are read: {"names", "days", "fees"}."""
    def read(body):
        asked = {'names': forms.names(body.get('names')), 'days': body.get('days'), 'fees': body.get('fees')}
        if asked['days'] is not None:
            if not re.fullmatch(r'\d{1,2}', str(asked['days'])) or int(asked['days']) > MAX_DAYS:
                raise forms.FormError(f'The days have to be a number from 0 to {MAX_DAYS}.')
            asked['days'] = int(asked['days'])
        if asked['fees'] not in (None, True, False):
            raise forms.FormError('The form is not valid.')
        return asked
    return _by_hand('rules', 'you', read, lambda a, sent, body, dry: store.save_you(a['names'], a['days'], a['fees'], sent, simulate=dry))


@app.route('/api/rules/person', methods=['POST'])
def save_person():
    """Somebody that you know: {"label", "names": how the banks write it, "answer": "income" | "refund" | null}."""
    def read(body):
        asked = {'id': body.get('id') and _read_id(body['id'], 'person'), 'label': forms.name(body.get('label')), 'names': forms.names(body.get('names')),
                 'answer': body.get('answer') or None}
        if not norm(asked['label']):
            raise forms.FormError('Write a name with letters.')
        if asked['answer'] not in (None, 'income', 'refund'):
            raise forms.FormError('Say what the money of this person is.')
        return asked
    return _by_hand('rules', 'person', read, lambda a, sent, body, dry: store.save_person(a['id'], a['label'], a['names'], a['answer'], sent, simulate=dry))


@app.route('/api/rules/person/remove', methods=['POST'])
def remove_person():
    return _by_hand('rules', 'remove person', lambda b: {'id': _read_id(b.get('id'), 'person')}, lambda a, sent, body, dry: store.remove_person(a['id'], sent, simulate=dry))


@app.route('/api/rules/file', methods=['POST'])
def rules_file():
    """An old rules.json that changed or is damaged: {"what": "read"} adds what is not here yet, {"what": "ignore"} goes on without it."""
    if not store.can_manage:
        return _fail(NOT_BY_HAND, 409)
    what = (request.get_json(silent=True) or {}).get('what')
    if what not in ('read', 'ignore'):
        return _fail('Say what to do with the file.')
    with data_lock:
        backup('rules')
        try:
            done = store.rules_file(what)
        except StorageError as ex:
            return _fail(str(ex), 409)
    return jsonify({'success': True, 'action_id': done.action_id}), 200


@app.route('/api/history', methods=['GET'])
def history():
    with data_lock:
        actions = store.history()
    return jsonify({'actions': [public(a) for a in reversed(actions)][:300]}), 200


@app.route('/api/history/undo', methods=['POST'])
def history_undo():
    """Take back one action. What fails stays pending and can be retried."""
    body = request.get_json(silent=True) or {}
    aid, dry = body.get('id'), bool(body.get('dry_run'))
    with data_lock:
        actions = store.history()
        action = next((a for a in actions if a['id'] == aid), None)
        if not action:
            return _fail('This change was not found.', 404)
        if action['undone']:
            return _fail('This change was already undone.', 409)
        later = blocked_by(actions, action)
        if later:
            what = 'this' if action['type'] in ('category', 'group', 'move', 'account', 'rules') else 'one of these movements'
            return _fail(f"You changed {what} afterwards ({later['title']}, {later['at'][:10]}). Undo that first.", 409)
        if not dry:
            backup('undo')
        try:
            done = store.undo(aid, simulate=dry)
        except UndoIncomplete as ex:
            if isinstance(ex.__cause__, Refused):
                return _fail(f'Nothing was undone: {ex}.'.replace('..', '.'), 409)
            return _fail(f"{ex.left} movement(s) could not be undone yet: {ex}. Press Undo again to continue.", 502)
    if dry:
        return _simulated(done.steps)
    return jsonify({'success': True}), 200


@app.route('/api/status', methods=['GET'])
def app_status():
    """What needs your attention: how fresh each bank is, and how many things wait for an answer."""
    with data_lock:
        data, starts = store.load_for_screens(), store.starts()
        waiting = candidates(data, reviewed_ids(store.history()))
        seen, covered = coverage(data), store.covered()
        # savings that are only known by what the main account says do not wait for a statement
        quiet = {a.name for a in _known_accounts().known if a.type in SET_ASIDE and a.name not in covered and a.bank in _readers() and _readers()[a.bank].pot}
    today = datetime.now().date()
    unsaid = [{'id': a['id'], 'account': a['account']} for a in data.get('accounts', []) if (starts.get(a['account']) or {}).get('known') is False]
    return jsonify({
        'banks': [{'bank': b, 'last': seen.get(b),
                   'days': (today - datetime.fromisoformat(seen[b]).date()).days if seen.get(b) else None} for b in _with_statements() if b not in quiet],
        'to_review': len(waiting), 'to_review_amount': round(sum(i['amount'] for i in waiting), 2),
        'uncategorized': sum(1 for e in data.get('expenses', []) if e.get('category') in ('', 'Uncategorized', None)),
        **{k: v for k, v in (('open_transfers', store.open_transfers()), ('no_balance', unsaid)) if v},
        'staged': 0 if store.example else len(list_staged())}), 200


@app.route('/api/settings', methods=['GET', 'POST'])
def settings():
    """Budgets and savings goal, shared by all your devices."""
    with data_lock:
        current = store.settings()
        if request.method == 'POST':
            body = request.get_json(silent=True) or {}
            try:
                if 'budgets' in body:
                    budgets = {str(k)[:80]: round(float(v), 2) for k, v in body['budgets'].items()}
                    if len(budgets) > 200 or not all(0 <= v < 1e9 for v in budgets.values()):
                        raise ValueError
                    current['budgets'] = budgets
                if 'savings_target' in body:
                    target = float(body['savings_target'])
                    if not 0 < target <= 100:
                        raise ValueError
                    current['savings_target'] = target
            except (TypeError, ValueError, AttributeError):
                return _fail('Invalid settings.')
            backup('settings')
            store.save_settings(current)
    return jsonify(current), 200


@app.route('/api/portfolio', methods=['GET'])
def portfolio():
    """What you own and what it cost, from the trades in your statements. No market prices."""
    with data_lock:
        ledger, data = store.trades(), store.load()
    results, positions = compute(ledger)
    open_ = [{'name': p['name'], 'shares': round(p['shares'], 6), 'cost': p['cost'], 'complete': p['complete'],
              'average': round(p['cost'] / p['shares'], 2) if p['shares'] > 1e-6 else None}
             for p in positions.values() if p['shares'] > 1e-6]
    sales = [{'name': t['name'], 'date': t['date'][:10], 'proceeds': t['amount'], **results[t['id']]}
             for t in ledger.values() if t['side'] == 'SELL']
    readers = _readers()
    brokers = {a.name for a in _known_accounts().known if a.bank in readers and readers[a.bank].trades}
    received = {'dividends': 0.0, 'interest': 0.0, 'saveback': 0.0}
    for r in data.get('incomes', []):
        text = (r.get('income') or '').lower()
        kind = 'dividends' if text.startswith('dividend') else 'saveback' if text.startswith('saveback') \
            else 'interest' if text.startswith('interest') and r.get('account') in brokers else None
        if kind:
            received[kind] = round(received[kind] + r['amount'], 2)
    return jsonify({
        'positions': sorted(open_, key=lambda p: -p['cost']), 'cost': round(sum(p['cost'] for p in open_), 2),
        'sales': sorted(sales, key=lambda s: s['date'], reverse=True),
        'realized': round(sum(s['gain'] or 0 for s in sales), 2), 'received': received,
        'since': min((t['date'][:10] for t in ledger.values()), default=None),
        'until': max((t['date'][:10] for t in ledger.values()), default=None)}), 200


@app.route('/api/suggest-categories', methods=['GET'])
def suggest_categories():
    """{expense id: category name} for uncategorized expenses, based on what you chose before."""
    with data_lock:
        data = store.load()
    memory = Memory(data.get('expenses', []), {c['category'] for c in data.get('categories', [])})
    out = {e['id']: memory.suggest(e.get('expense')) for e in data.get('expenses', [])
           if e.get('id') and e.get('category') in ('', 'Uncategorized', None)}
    if store.can_manage:
        mine = [c['category'] for c in data.get('categories', []) if c.get('category')]
        texts = {e['id']: e.get('expense') for e in data.get('expenses', []) if e.get('id') in out}
        out = {k: v or guess(original_description(texts[k]), mine) for k, v in out.items()}
    return jsonify({k: v for k, v in out.items() if v}), 200


@app.route('/api/audit', methods=['GET'])
def audit():
    """Data-health report on what is currently stored (read-only)."""
    with data_lock:
        data = store.load()
    rules = store.rules()
    own = {re.sub(r'\W', '', n.lower()) for n in rules.get('own_names', [])}
    issues = []
    for t in data.get('transfers', []):
        if not t.get('from') or not t.get('to'):
            issues.append({'type': 'transfer_missing_account', 'date': t['date'][:10], 'amount': t['amount'],
                           'text': t.get('transaction'), 'hint': 'Origin or destination account is empty, so it is not counted as income/expense nor as a proper transfer.'})
        elif t['from'] == t['to']:
            issues.append({'type': 'transfer_same_account', 'date': t['date'][:10], 'amount': t['amount'], 'text': t.get('transaction')})
    for kind, field in (('expenses', 'expense'), ('incomes', 'income')):
        for r in data.get(kind, []):
            txt = re.sub(r'\W', '', (r.get(field) or '').lower())
            if any(o and o in txt for o in own):
                issues.append({'type': 'own_name_not_transfer', 'date': r['date'][:10], 'amount': r['amount'], 'text': r.get(field),
                               'hint': f'Stored as {kind[:-1]} but the text contains your own name - probably an internal transfer.'})
    unc = [e for e in data.get('expenses', []) if e.get('category') in ('', 'Uncategorized', None)]
    age = None
    if data.get('last_synced_iso'):
        age = round((datetime.now() - datetime.fromisoformat(data['last_synced_iso'])).total_seconds() / 3600, 1)
    return jsonify({'issues': issues, 'uncategorized': len(unc), 'hours_since_sync': age,
                    'counts': {k: len(data.get(k, [])) for k in ('incomes', 'expenses', 'transfers')}}), 200


if __name__ == '__main__':
    app.run(host=os.environ.get('HOST', '0.0.0.0'), port=int(os.environ.get('PORT', '5000')), debug=False)
