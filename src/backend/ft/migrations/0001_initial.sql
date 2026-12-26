-- FinanceTracker: initial schema (SQLite 3.37 or newer).
-- Used when STORAGE=sqlite. Once released, never edit this file: add 0002_*.sql instead.
--
-- Conventions
--   *_minor   whole number of the currency's smallest unit (12.34 EUR = 1234). STRICT rejects 12.34.
--   *_e8      whole number of 0.00000001 units (1.5 shares = 150000000).
--   date      'YYYY-MM-DD' and time 'HH:MM:SS' exactly as the bank gives them, no time zone conversion.
--   *_at      moments of the app itself, UTC 'YYYY-MM-DDTHH:MM:SSZ'.
--   id        opaque text. Movements migrated from Notion keep their old id.
-- Every connection must run PRAGMA foreign_keys = ON.

-- ---------------------------------------------------------------- accounts
CREATE TABLE accounts (
    id                    TEXT PRIMARY KEY NOT NULL,
    name                  TEXT NOT NULL UNIQUE CHECK (trim(name) <> ''),
    type                  TEXT NOT NULL CHECK (type IN ('checking', 'savings', 'pocket', 'investment', 'cash', 'other')),
    bank                  TEXT,                 -- statement format ('revolut'...); several accounts may share it
    currency              TEXT NOT NULL CHECK (currency GLOB '[A-Z][A-Z][A-Z]'),
    opening_balance_minor INTEGER NOT NULL DEFAULT 0,
    cash_account_id       TEXT REFERENCES accounts (id),    -- investment account: where purchases are paid from
    fees_as_expense       INTEGER NOT NULL DEFAULT 0 CHECK (fees_as_expense IN (0, 1)),
    created_at            TEXT NOT NULL,
    archived_at           TEXT,
    UNIQUE (id, currency),                      -- target of the composite keys that forbid mixing currencies
    CHECK (cash_account_id IS NULL OR (type = 'investment' AND cash_account_id <> id))
) STRICT;

-- How a statement refers to one of your own accounts.
CREATE TABLE account_identifiers (
    kind       TEXT NOT NULL CHECK (kind IN ('iban', 'card_last4')),
    value      TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts (id),
    origin     TEXT NOT NULL CHECK (origin IN ('user', 'learned')),
    PRIMARY KEY (kind, value)
) STRICT;

-- ---------------------------------------------------------------- categories and budgets
CREATE TABLE categories (
    id                   TEXT PRIMARY KEY NOT NULL,
    name                 TEXT NOT NULL UNIQUE CHECK (trim(name) <> ''),
    monthly_budget_minor INTEGER CHECK (monthly_budget_minor >= 0),     -- NULL = no budget, in the base currency
    role                 TEXT UNIQUE CHECK (role IN ('investment_loss')),   -- used by the app whatever its name is
    archived_at          TEXT
) STRICT;

-- ---------------------------------------------------------------- history (undo)
CREATE TABLE actions (
    id        TEXT PRIMARY KEY NOT NULL,
    seq       INTEGER NOT NULL UNIQUE,          -- order of the changes: several can share the same second
    at        TEXT NOT NULL,
    type      TEXT NOT NULL,                    -- import, edit, refund, keep...
    title     TEXT NOT NULL,
    summary   TEXT CHECK (json_valid(summary)), -- only for the history screen (files, total)
    undone_at TEXT
) STRICT;

CREATE TABLE action_steps (
    action_id TEXT NOT NULL REFERENCES actions (id) ON DELETE CASCADE,
    position  INTEGER NOT NULL,
    op        TEXT NOT NULL CHECK (op IN ('create', 'update', 'archive')),
    entity    TEXT NOT NULL CHECK (entity IN ('movement', 'account', 'account_identifier', 'category', 'trade',
                                              'rule', 'person', 'setting')),
    entity_id TEXT NOT NULL,
    before    TEXT CHECK (json_valid(before)),  -- only what was edited; description, note and subtype go together
    after     TEXT CHECK (json_valid(after)),
    PRIMARY KEY (action_id, position),
    CHECK (op <> 'update' OR (before IS NOT NULL AND after IS NOT NULL))
) STRICT;
CREATE INDEX action_steps_entity ON action_steps (entity, entity_id);

-- ---------------------------------------------------------------- imports: where every movement comes from
CREATE TABLE imports (
    id        TEXT PRIMARY KEY NOT NULL,
    at        TEXT NOT NULL,
    source    TEXT NOT NULL CHECK (source IN ('statement', 'notion', 'zip')),
    action_id TEXT UNIQUE REFERENCES actions (id)       -- NULL when nothing new was found
) STRICT;

CREATE TABLE statement_files (
    id         TEXT PRIMARY KEY NOT NULL,
    import_id  TEXT NOT NULL REFERENCES imports (id),
    account_id TEXT NOT NULL REFERENCES accounts (id),
    name       TEXT,
    sha256     TEXT,
    date_from  TEXT CHECK (date(date_from) IS date_from),
    date_to    TEXT CHECK (date(date_to) IS date_to),
    UNIQUE (id, account_id)
) STRICT;
CREATE INDEX statement_files_import ON statement_files (import_id);
CREATE INDEX statement_files_account ON statement_files (account_id, date_to);

-- One line of a bank statement, stored once however many files contain it.
CREATE TABLE statement_lines (
    id                  TEXT PRIMARY KEY NOT NULL,
    file_id             TEXT NOT NULL,
    account_id          TEXT NOT NULL,
    row_number          INTEGER NOT NULL,
    line_key            TEXT NOT NULL,          -- 'ref:<bank id>', or 'hash:<content>:<n>' if the bank gives none
    date                TEXT NOT NULL CHECK (date(date) IS date),
    time                TEXT CHECK (time(time) IS time),
    amount_minor        INTEGER NOT NULL,       -- signed, as the bank shows it
    fee_minor           INTEGER NOT NULL DEFAULT 0,
    balance_after_minor INTEGER,
    description         TEXT NOT NULL,
    raw_type            TEXT,
    counterparty        TEXT,
    counterparty_iban   TEXT,
    mcc                 TEXT,
    UNIQUE (account_id, line_key),
    FOREIGN KEY (file_id, account_id) REFERENCES statement_files (id, account_id)
) STRICT;
CREATE INDEX statement_lines_file ON statement_lines (file_id);

-- ---------------------------------------------------------------- investments
CREATE TABLE assets (
    id   TEXT PRIMARY KEY NOT NULL,
    code TEXT NOT NULL UNIQUE,                  -- ISIN or symbol; the name if the broker gives neither
    name TEXT NOT NULL
) STRICT;

-- Every purchase and sale seen. Cost and profit (FIFO) are always calculated from here.
CREATE TABLE trades (
    id                TEXT PRIMARY KEY NOT NULL,
    account_id        TEXT NOT NULL,            -- the investment account
    currency          TEXT NOT NULL,
    broker_ref        TEXT NOT NULL,            -- broker's id, or a hash of the content if there is none
    asset_id          TEXT NOT NULL REFERENCES assets (id),
    side              TEXT NOT NULL CHECK (side IN ('BUY', 'SELL')),
    date              TEXT NOT NULL CHECK (date(date) IS date),
    time              TEXT CHECK (time(time) IS time),
    shares_e8         INTEGER NOT NULL CHECK (shares_e8 >= 0),  -- 0 = the statement did not say
    price_e8          INTEGER CHECK (price_e8 >= 0),
    amount_minor      INTEGER NOT NULL CHECK (amount_minor >= 0),
    fee_minor         INTEGER NOT NULL DEFAULT 0 CHECK (fee_minor >= 0),
    tax_minor         INTEGER NOT NULL DEFAULT 0 CHECK (tax_minor >= 0),
    manual_cost_minor INTEGER CHECK (manual_cost_minor >= 0),   -- typed by the user when purchases are missing
    line_id           TEXT REFERENCES statement_lines (id),
    UNIQUE (account_id, broker_ref),
    FOREIGN KEY (account_id, currency) REFERENCES accounts (id, currency),
    CHECK (manual_cost_minor IS NULL OR side = 'SELL')
) STRICT;
CREATE INDEX trades_fifo ON trades (asset_id, date, time);
CREATE INDEX trades_line ON trades (line_id);

-- ---------------------------------------------------------------- movements
-- Money leaves from_account_id and enters to_account_id:
--   expense   from -> outside      money back is a NEGATIVE expense in the category of the purchase
--   income    outside -> to
--   transfer  from -> to
CREATE TABLE movements (
    id               TEXT PRIMARY KEY NOT NULL,
    kind             TEXT NOT NULL CHECK (kind IN ('expense', 'income', 'transfer')),
    subtype          TEXT CHECK (subtype IN ('refund', 'payback', 'purchase', 'sale', 'realized_result', 'fee', 'tax',
                                             'dividend', 'interest', 'saveback', 'reward')),
    date             TEXT NOT NULL CHECK (date(date) IS date),
    time             TEXT CHECK (time(time) IS time),
    amount_minor     INTEGER NOT NULL CHECK (amount_minor <> 0),
    currency         TEXT NOT NULL,
    from_account_id  TEXT,
    to_account_id    TEXT,
    category_id      TEXT REFERENCES categories (id),       -- NULL = uncategorized
    description      TEXT NOT NULL,                         -- the bank's text, without prefixes or note
    note             TEXT CHECK (trim(note) <> ''),
    gross_minor      INTEGER CHECK (gross_minor >= 0),      -- income before withholding
    withheld_minor   INTEGER CHECK (withheld_minor >= 0),
    trade_id         TEXT REFERENCES trades (id),
    refund_of_id     TEXT REFERENCES movements (id),        -- the purchase this money comes back from
    income_confirmed INTEGER NOT NULL DEFAULT 0 CHECK (income_confirmed IN (0, 1)),  -- do not ask again
    needs_review     INTEGER NOT NULL DEFAULT 0 CHECK (needs_review IN (0, 1)),      -- old incomplete data only
    import_id        TEXT REFERENCES imports (id),          -- NULL = typed by hand
    created_at       TEXT NOT NULL,
    updated_at       TEXT NOT NULL,
    deleted_at       TEXT,                                  -- archived: never counted, can be restored
    FOREIGN KEY (from_account_id, currency) REFERENCES accounts (id, currency),
    FOREIGN KEY (to_account_id, currency) REFERENCES accounts (id, currency),
    CHECK (kind <> 'expense' OR to_account_id IS NULL),
    CHECK (kind <> 'income' OR from_account_id IS NULL),
    CHECK (needs_review = 1
        OR (kind = 'expense' AND from_account_id IS NOT NULL)
        OR (kind = 'income' AND to_account_id IS NOT NULL AND amount_minor > 0)
        OR (kind = 'transfer' AND from_account_id IS NOT NULL AND to_account_id IS NOT NULL
            AND from_account_id <> to_account_id AND amount_minor > 0)),
    CHECK (category_id IS NULL OR kind = 'expense'),
    CHECK (income_confirmed = 0 OR kind = 'income'),
    -- COALESCE: a CHECK whose result is NULL would pass
    CHECK (COALESCE(subtype, '') NOT IN ('refund', 'payback') OR (kind = 'expense' AND amount_minor < 0)),
    CHECK (COALESCE(subtype, '') NOT IN ('purchase', 'sale') OR kind = 'transfer'),
    CHECK (COALESCE(subtype, '') <> 'realized_result' OR (kind <> 'transfer' AND amount_minor > 0)),
    CHECK (refund_of_id IS NULL OR (COALESCE(subtype, '') IN ('refund', 'payback') AND refund_of_id <> id))
) STRICT;
CREATE INDEX movements_date ON movements (date) WHERE deleted_at IS NULL;
CREATE INDEX movements_amount ON movements (amount_minor, date) WHERE deleted_at IS NULL;   -- finds likely duplicates
CREATE INDEX movements_from ON movements (from_account_id, date);
CREATE INDEX movements_to ON movements (to_account_id, date);
CREATE INDEX movements_category ON movements (category_id, date);
CREATE INDEX movements_import ON movements (import_id);
CREATE INDEX movements_refund_of ON movements (refund_of_id) WHERE refund_of_id IS NOT NULL;
-- A trade has at most one live sale, one result, one fee...
CREATE UNIQUE INDEX movements_trade ON movements (trade_id, subtype) WHERE trade_id IS NOT NULL AND deleted_at IS NULL;

-- Which statement lines a movement comes from. An own transfer has two lines (one per bank); a line with a fee
-- gives two movements, each with its own `part`.
CREATE TABLE movement_lines (
    movement_id TEXT NOT NULL REFERENCES movements (id),
    line_id     TEXT NOT NULL REFERENCES statement_lines (id),
    part        TEXT NOT NULL DEFAULT 'main' CHECK (part IN ('main', 'result', 'fee', 'tax')),
    origin      TEXT NOT NULL DEFAULT 'import' CHECK (origin IN ('import', 'match')),   -- match = already stored, tied later by amount and date
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),    -- kept by the trigger below
    PRIMARY KEY (movement_id, line_id, part)
) STRICT;
-- The real protection against duplicates: a bank line can be behind only one live movement.
CREATE UNIQUE INDEX movement_lines_once ON movement_lines (line_id, part) WHERE active = 1;

-- Archiving a movement frees its bank lines, so an undone import can be imported again. Restoring it takes them
-- back, and fails if another movement is using them by then.
CREATE TRIGGER movements_free_lines AFTER UPDATE OF deleted_at ON movements
WHEN (OLD.deleted_at IS NULL) <> (NEW.deleted_at IS NULL)
BEGIN
    UPDATE movement_lines SET active = (NEW.deleted_at IS NULL) WHERE movement_id = NEW.id;
END;

-- ---------------------------------------------------------------- rules and learning
CREATE TABLE rules (
    id                 TEXT PRIMARY KEY NOT NULL,
    priority           INTEGER NOT NULL DEFAULT 100,        -- lowest first
    account_id         TEXT REFERENCES accounts (id),       -- statement it applies to; NULL = all
    direction          TEXT CHECK (direction IN ('in', 'out')),
    applies_to         TEXT NOT NULL DEFAULT 'any' CHECK (applies_to IN ('any', 'transfer', 'own_transfer')),
    match              TEXT NOT NULL CHECK (match IN ('exact', 'prefix', 'contains', 'regex')),     -- only exact minds case
    pattern            TEXT NOT NULL CHECK (pattern <> ''),
    result             TEXT NOT NULL CHECK (result IN ('transfer', 'income', 'expense', 'refund', 'check')),
    counter_account_id TEXT REFERENCES accounts (id),       -- the other side of a transfer
    category_id        TEXT REFERENCES categories (id),
    certain            INTEGER NOT NULL DEFAULT 0 CHECK (certain IN (0, 1)),    -- 0 = a guess the other statement can correct
    origin             TEXT NOT NULL CHECK (origin IN ('default', 'user', 'learned')),
    enabled            INTEGER NOT NULL DEFAULT 1 CHECK (enabled IN (0, 1)),
    CHECK (result = 'transfer' OR counter_account_id IS NULL)
) STRICT;
CREATE UNIQUE INDEX rules_learned_once ON rules (account_id, direction, pattern) WHERE origin = 'learned';

CREATE TABLE people (
    name_key    TEXT PRIMARY KEY NOT NULL,      -- name without accents, spaces or case
    label       TEXT NOT NULL,
    incoming_as TEXT CHECK (incoming_as IN ('income', 'refund'))    -- NULL = ask
) STRICT;

CREATE TABLE merchant_types (
    merchant TEXT PRIMARY KEY NOT NULL,
    mcc      TEXT NOT NULL
) STRICT;

CREATE TABLE settings (
    key   TEXT PRIMARY KEY NOT NULL,            -- base_currency, savings_target, own_names, match_window_days
    value TEXT NOT NULL CHECK (json_valid(value))
) STRICT;

-- ---------------------------------------------------------------- calculated, never stored
CREATE VIEW account_balances AS
SELECT a.id AS account_id, a.currency,
       a.opening_balance_minor
       + COALESCE((SELECT SUM(m.amount_minor) FROM movements m WHERE m.to_account_id = a.id AND m.deleted_at IS NULL), 0)
       - COALESCE((SELECT SUM(m.amount_minor) FROM movements m WHERE m.from_account_id = a.id AND m.deleted_at IS NULL), 0)
       AS balance_minor
FROM accounts a;

-- Last day covered by statements. Undoing an import takes its files out.
CREATE VIEW account_coverage AS
SELECT f.account_id, MAX(f.date_to) AS covered_to
FROM statement_files f
JOIN imports i ON i.id = f.import_id
LEFT JOIN actions a ON a.id = i.action_id
WHERE a.undone_at IS NULL
GROUP BY f.account_id;
