BEGIN TRANSACTION;
CREATE TABLE account_identifiers (
    kind       TEXT NOT NULL CHECK (kind IN ('iban', 'card_last4')),
    value      TEXT NOT NULL,
    account_id TEXT NOT NULL REFERENCES accounts (id),
    origin     TEXT NOT NULL CHECK (origin IN ('user', 'learned')),
    PRIMARY KEY (kind, value)
) STRICT;
INSERT INTO "account_identifiers" VALUES('iban','ES1100000000000000000001','x0001','learned');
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
INSERT INTO "accounts" VALUES('x0001','Revolut','checking','revolut','EUR',0,NULL,0,'2026-01-01T08:00:00Z',NULL);
INSERT INTO "accounts" VALUES('x0002','ImaginBank','checking','imaginbank','EUR',1001,NULL,0,'2026-01-01T08:00:00Z',NULL);
INSERT INTO "accounts" VALUES('x0003','Trade Republic','checking','trade_republic','EUR',2002,NULL,0,'2026-01-01T08:00:00Z',NULL);
INSERT INTO "accounts" VALUES('x0004','Trade Republic - Wallet','investment',NULL,'EUR',3003,'x0003',0,'2026-01-01T08:00:00Z',NULL);
INSERT INTO "accounts" VALUES('x0005','MyInvestor','other',NULL,'EUR',4004,NULL,0,'2026-01-01T08:00:00Z',NULL);
INSERT INTO "accounts" VALUES('x0006','Liquidity (Paid Account)','other',NULL,'EUR',5005,NULL,0,'2026-01-01T08:00:00Z',NULL);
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
INSERT INTO "action_steps" VALUES('f03a3b1b4086',1,'create','movement','x0007',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',2,'create','movement','x0008',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',3,'create','movement','x0009',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',4,'create','movement','x0010',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',5,'create','movement','x0011',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',6,'create','movement','x0012',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',7,'create','movement','x0013',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',8,'create','movement','x0014',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',9,'create','movement','x0015',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',10,'create','movement','x0016',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',11,'create','movement','x0017',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',12,'create','movement','x0018',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',13,'create','movement','x0019',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',14,'create','movement','x0020',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',15,'create','movement','x0021',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',16,'create','movement','x0022',NULL,NULL);
INSERT INTO "action_steps" VALUES('f03a3b1b4086',17,'create','account_identifier','iban:ES1100000000000000000001',NULL,'{"account_id": "x0001"}');
INSERT INTO "action_steps" VALUES('f03a3b1b4086',18,'update','person','patpartner','{"incoming_as": null}','{"incoming_as": "income"}');
INSERT INTO "action_steps" VALUES('f03a3b1b4086',19,'update','person','someoneelse','{"incoming_as": null}','{"incoming_as": "income"}');
INSERT INTO "action_steps" VALUES('f03a3b1b4086',20,'create','rule','x0023',NULL,NULL);
INSERT INTO "action_steps" VALUES('517627199064',1,'create','movement','x0024',NULL,NULL);
INSERT INTO "action_steps" VALUES('517627199064',2,'create','movement','x0025',NULL,NULL);
INSERT INTO "action_steps" VALUES('517627199064',3,'create','movement','x0026',NULL,NULL);
INSERT INTO "action_steps" VALUES('517627199064',4,'create','movement','x0027',NULL,NULL);
INSERT INTO "action_steps" VALUES('517627199064',5,'create','movement','x0028',NULL,NULL);
INSERT INTO "action_steps" VALUES('279662450992',1,'create','movement','x0029',NULL,NULL);
INSERT INTO "action_steps" VALUES('279662450992',2,'create','movement','x0030',NULL,NULL);
INSERT INTO "action_steps" VALUES('279662450992',3,'update','trade','x0031','{"manual_cost_minor": null}','{"manual_cost_minor": 4550}');
INSERT INTO "action_steps" VALUES('fb5fcc7cbd03',1,'archive','movement','x0032',NULL,NULL);
INSERT INTO "action_steps" VALUES('fb5fcc7cbd03',2,'create','movement','x0033',NULL,NULL);
INSERT INTO "action_steps" VALUES('ad236cbb5518',1,'update','movement','x0034','{"income_confirmed": 0}','{"income_confirmed": 1}');
INSERT INTO "action_steps" VALUES('b71a71e844d1',1,'update','movement','x0019','{"description": "Decathlon", "note": null, "subtype": null, "category_id": null}','{"description": "Decathlon", "note": "shoes", "subtype": null, "category_id": "x0035"}');
CREATE TABLE actions (
    id        TEXT PRIMARY KEY NOT NULL,
    seq       INTEGER NOT NULL UNIQUE,          -- order of the changes: several can share the same second
    at        TEXT NOT NULL,
    type      TEXT NOT NULL,                    -- import, edit, refund, keep...
    title     TEXT NOT NULL,
    summary   TEXT CHECK (json_valid(summary)), -- only for the history screen (files, total)
    undone_at TEXT
, request_id TEXT, request_digest TEXT) STRICT;
INSERT INTO "actions" VALUES('f03a3b1b4086',1,'2026-12-25T18:31:31Z','import','Statement import','{"files": ["Revolut 2026-09-02 to 2026-10-25", "ImaginBank 2026-09-02 to 2026-09-03", "Trade Republic 2026-09-02 to 2026-09-06"], "total": 16}',NULL,NULL,NULL);
INSERT INTO "actions" VALUES('517627199064',2,'2026-12-25T18:31:32Z','import','Statement import','{"files": ["Trade Republic 2026-09-01 to 2026-10-01"], "total": 5}',NULL,NULL,NULL);
INSERT INTO "actions" VALUES('279662450992',3,'2026-12-25T18:31:32Z','import','Statement import','{"files": ["Trade Republic 2026-10-05 to 2026-10-05"], "total": 2}',NULL,NULL,NULL);
INSERT INTO "actions" VALUES('fb5fcc7cbd03',4,'2026-12-25T18:31:32Z','refund','Shopland 0','{"total": 30.0}',NULL,NULL,NULL);
INSERT INTO "actions" VALUES('ad236cbb5518',5,'2026-12-25T18:31:32Z','keep','Shopland 1','{"total": 31.0}',NULL,NULL,NULL);
INSERT INTO "actions" VALUES('8f45bd595c98',6,'2026-12-25T18:31:32Z','refund','Shopland 2','{"total": 32.0}','2026-12-25T18:31:32Z',NULL,NULL);
INSERT INTO "actions" VALUES('b71a71e844d1',7,'2026-12-25T18:31:32Z','edit','Decathlon','{}',NULL,NULL,NULL);
CREATE TABLE assets (
    id   TEXT PRIMARY KEY NOT NULL,
    code TEXT NOT NULL UNIQUE,                  -- ISIN or symbol; the name if the broker gives neither
    name TEXT NOT NULL
) STRICT;
INSERT INTO "assets" VALUES('x0036','XX1','ACME');
INSERT INTO "assets" VALUES('x0037','IE0','World ETF');
INSERT INTO "assets" VALUES('x0038','ZZ9','LOST');
CREATE TABLE categories (
    id                   TEXT PRIMARY KEY NOT NULL,
    name                 TEXT NOT NULL UNIQUE CHECK (trim(name) <> ''),
    monthly_budget_minor INTEGER CHECK (monthly_budget_minor >= 0),     -- NULL = no budget, in the base currency
    role                 TEXT UNIQUE CHECK (role IN ('investment_loss')),   -- used by the app whatever its name is
    archived_at          TEXT
) STRICT;
INSERT INTO "categories" VALUES('x0039','Shopping',7550,NULL,NULL);
INSERT INTO "categories" VALUES('x0035','Leisure',NULL,NULL,NULL);
INSERT INTO "categories" VALUES('x0040','Investment',NULL,NULL,NULL);
CREATE TABLE imports (
    id        TEXT PRIMARY KEY NOT NULL,
    at        TEXT NOT NULL,
    source    TEXT NOT NULL CHECK (source IN ('statement', 'notion', 'zip')),
    action_id TEXT UNIQUE REFERENCES actions (id)       -- NULL when nothing new was found
) STRICT;
INSERT INTO "imports" VALUES('x0041','2026-12-25T18:31:32Z','notion',NULL);
CREATE TABLE merchant_types (
    merchant TEXT PRIMARY KEY NOT NULL,
    mcc      TEXT NOT NULL
) STRICT;
CREATE TABLE movement_lines (
    movement_id TEXT NOT NULL REFERENCES movements (id),
    line_id     TEXT NOT NULL REFERENCES statement_lines (id),
    part        TEXT NOT NULL DEFAULT 'main' CHECK (part IN ('main', 'result', 'fee', 'tax')),
    origin      TEXT NOT NULL DEFAULT 'import' CHECK (origin IN ('import', 'match')),   -- match = already stored, tied later by amount and date
    active      INTEGER NOT NULL DEFAULT 1 CHECK (active IN (0, 1)),    -- kept by the trigger below
    PRIMARY KEY (movement_id, line_id, part)
) STRICT;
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
INSERT INTO "movements" VALUES('x0034','income',NULL,'2026-05-11',NULL,3100,'EUR',NULL,'x0001',NULL,'Shopland 1',NULL,NULL,NULL,NULL,NULL,1,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0042','income',NULL,'2026-05-12',NULL,3200,'EUR',NULL,'x0001',NULL,'Shopland 2',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0043','income',NULL,'2026-05-21',NULL,810,'EUR',NULL,'x0003',NULL,'Dividend ACME',NULL,1000,190,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0009','income',NULL,'2026-10-17','18:25:31',6600,'EUR',NULL,'x0001',NULL,'Transferencia de PAT PARTNER',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0011','income',NULL,'2026-09-05','18:25:06',3000,'EUR',NULL,'x0003',NULL,'Incoming transfer from Someone Else',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0014','income',NULL,'2026-09-03','18:25:06',810,'EUR',NULL,'x0003',NULL,'Onboarding cash reward',NULL,1000,190,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0022','income',NULL,'2026-09-02','00:00:00',6282,'EUR',NULL,'x0002',NULL,'TRANSFER. EN DIV.',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0025','income','realized_result','2026-10-01','10:00:00',9000,'EUR',NULL,'x0004',NULL,'Realized gain - ACME',NULL,NULL,NULL,'x0044',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0030','income','realized_result','2026-10-05','10:00:00',1450,'EUR',NULL,'x0004',NULL,'Realized gain - LOST',NULL,NULL,NULL,'x0031',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0045','expense',NULL,'2026-05-02',NULL,3000,'EUR','x0001',NULL,'x0039','Shopland',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0046','expense','refund','2026-05-20','23:59:59',-450,'EUR','x0001',NULL,'x0039','Shopland','wrong size',NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0008','expense',NULL,'2026-10-23','10:50:41',534,'EUR','x0001',NULL,NULL,'Transferencia a PAT PARTNER',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0010','expense',NULL,'2026-09-06','18:25:06',300,'EUR','x0003',NULL,NULL,'mystery',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0016','expense',NULL,'2026-09-03','18:22:46',100,'EUR','x0003',NULL,NULL,'Fee - World ETF',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0019','expense',NULL,'2026-09-02','13:34:14',998,'EUR','x0001',NULL,'x0035','Decathlon','shoes',NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0020','expense',NULL,'2026-09-02','13:34:14',1,'EUR','x0001',NULL,NULL,'Fee - Decathlon',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0021','expense',NULL,'2026-09-02','00:00:00',6400,'EUR','x0002',NULL,NULL,'BIZUM ENVIADO',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0026','expense',NULL,'2026-10-01','10:00:00',100,'EUR','x0003',NULL,NULL,'Fee - ACME',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0033','expense','refund','2026-05-10',NULL,-3000,'EUR','x0001',NULL,'x0039','Shopland 0',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0047','transfer',NULL,'2026-04-01',NULL,1500,'EUR','x0001',NULL,NULL,'Old transfer',NULL,NULL,NULL,NULL,NULL,0,1,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0007','transfer',NULL,'2026-10-25','10:00:00',7700,'EUR','x0001','x0003',NULL,'To Jane Doe',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0012','transfer',NULL,'2026-09-04','10:00:00',20000,'EUR','x0006','x0001',NULL,'Desde EUR Liquidez (X)',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0013','transfer',NULL,'2026-09-03','20:55:04',55000,'EUR','x0001','x0005',NULL,'To JANE DOE',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0015','transfer','purchase','2026-09-03','18:22:46',5000,'EUR','x0003','x0004',NULL,'Buy World ETF',NULL,NULL,NULL,'x0048',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0017','transfer',NULL,'2026-09-03','00:00:00',86100,'EUR','x0002','x0001',NULL,'Revolut**9999*',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0018','transfer',NULL,'2026-09-02','19:12:23',522000,'EUR','x0001','x0003',NULL,'To Jane Doe',NULL,NULL,NULL,NULL,NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0024','transfer','sale','2026-10-01','10:00:00',35000,'EUR','x0004','x0003',NULL,'Sell ACME',NULL,NULL,NULL,'x0044',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0027','transfer','purchase','2026-09-02','10:00:00',36000,'EUR','x0003','x0004',NULL,'Buy ACME',NULL,NULL,NULL,'x0049',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0028','transfer','purchase','2026-09-01','10:00:00',20000,'EUR','x0003','x0004',NULL,'Buy ACME',NULL,NULL,NULL,'x0050',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0029','transfer','sale','2026-10-05','10:00:00',6000,'EUR','x0004','x0003',NULL,'Sell LOST',NULL,NULL,NULL,'x0031',NULL,0,0,'x0041','2026-01-01T08:00:00Z','2026-01-02T09:00:00Z',NULL);
INSERT INTO "movements" VALUES('x0032','income',NULL,'2026-05-10',NULL,3000,'EUR',NULL,'x0001',NULL,'Shopland 0',NULL,3000,0,NULL,NULL,0,0,'x0041','2026-12-25T18:31:32Z','2026-12-25T18:31:32Z','2026-12-25T18:31:32Z');
CREATE TABLE people (
    name_key    TEXT PRIMARY KEY NOT NULL,      -- name without accents, spaces or case
    label       TEXT NOT NULL,
    incoming_as TEXT CHECK (incoming_as IN ('income', 'refund'))    -- NULL = ask
) STRICT;
INSERT INTO "people" VALUES('patpartner','patpartner','income');
INSERT INTO "people" VALUES('someoneelse','Someone Else','income');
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
INSERT INTO "rules" VALUES('x0023',100,'x0001','out','own_transfer','exact','To JANE DOE','transfer','x0005',NULL,0,'learned',1);
CREATE TABLE settings (
    key   TEXT PRIMARY KEY NOT NULL,            -- base_currency, savings_target, own_names, match_window_days
    value TEXT NOT NULL CHECK (json_valid(value))
) STRICT;
INSERT INTO "settings" VALUES('savings_target','25.0');
INSERT INTO "settings" VALUES('budgets','{"Nothing": 3.0}');
INSERT INTO "settings" VALUES('notion_import','{"at": "2026-12-25T18:31:32Z", "fingerprint": "8873464e6df85d7d80ddbcaafbfde52df0e91794813e4fa5b92f2209f7776de8"}');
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
INSERT INTO "statement_files" VALUES('x0051','x0041','x0001',NULL,NULL,NULL,'2026-10-25');
INSERT INTO "statement_files" VALUES('x0052','x0041','x0002',NULL,NULL,NULL,'2026-09-03');
INSERT INTO "statement_files" VALUES('x0053','x0041','x0003',NULL,NULL,NULL,'2026-10-05');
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
INSERT INTO "trades" VALUES('x0048','x0004','EUR','id2','x0037','BUY','2026-09-03','18:22:46',4000000,2400000000,5000,100,0,NULL,NULL);
INSERT INTO "trades" VALUES('x0050','x0004','EUR','BUY-XX1-09-01','x0036','BUY','2026-09-01','10:00:00',400000000,5000000000,20000,0,0,NULL,NULL);
INSERT INTO "trades" VALUES('x0049','x0004','EUR','BUY-XX1-09-02','x0036','BUY','2026-09-02','10:00:00',600000000,6000000000,36000,0,0,NULL,NULL);
INSERT INTO "trades" VALUES('x0044','x0004','EUR','SELL-XX1-10-01','x0036','SELL','2026-10-01','10:00:00',500000000,7000000000,35000,100,0,NULL,NULL);
INSERT INTO "trades" VALUES('x0031','x0004','EUR','SELL-ZZ9-10-05','x0038','SELL','2026-10-05','10:00:00',300000000,2000000000,6000,0,0,4550,NULL);
CREATE INDEX action_steps_entity ON action_steps (entity, entity_id);
CREATE INDEX statement_files_import ON statement_files (import_id);
CREATE INDEX statement_files_account ON statement_files (account_id, date_to);
CREATE INDEX statement_lines_file ON statement_lines (file_id);
CREATE INDEX trades_fifo ON trades (asset_id, date, time);
CREATE INDEX trades_line ON trades (line_id);
CREATE INDEX movements_date ON movements (date) WHERE deleted_at IS NULL;
CREATE INDEX movements_amount ON movements (amount_minor, date) WHERE deleted_at IS NULL;
CREATE INDEX movements_from ON movements (from_account_id, date);
CREATE INDEX movements_to ON movements (to_account_id, date);
CREATE INDEX movements_category ON movements (category_id, date);
CREATE INDEX movements_import ON movements (import_id);
CREATE INDEX movements_refund_of ON movements (refund_of_id) WHERE refund_of_id IS NOT NULL;
CREATE UNIQUE INDEX movements_trade ON movements (trade_id, subtype) WHERE trade_id IS NOT NULL AND deleted_at IS NULL;
CREATE UNIQUE INDEX movement_lines_once ON movement_lines (line_id, part) WHERE active = 1;
CREATE TRIGGER movements_free_lines AFTER UPDATE OF deleted_at ON movements
WHEN (OLD.deleted_at IS NULL) <> (NEW.deleted_at IS NULL)
BEGIN
    UPDATE movement_lines SET active = (NEW.deleted_at IS NULL) WHERE movement_id = NEW.id;
END;
CREATE UNIQUE INDEX rules_learned_once ON rules (account_id, direction, pattern) WHERE origin = 'learned';
CREATE VIEW account_balances AS
SELECT a.id AS account_id, a.currency,
       a.opening_balance_minor
       + COALESCE((SELECT SUM(m.amount_minor) FROM movements m WHERE m.to_account_id = a.id AND m.deleted_at IS NULL), 0)
       - COALESCE((SELECT SUM(m.amount_minor) FROM movements m WHERE m.from_account_id = a.id AND m.deleted_at IS NULL), 0)
       AS balance_minor
FROM accounts a;
CREATE VIEW account_coverage AS
SELECT f.account_id, MAX(f.date_to) AS covered_to
FROM statement_files f
JOIN imports i ON i.id = f.import_id
LEFT JOIN actions a ON a.id = i.action_id
WHERE a.undone_at IS NULL
GROUP BY f.account_id;
CREATE UNIQUE INDEX actions_request ON actions (request_id) WHERE request_id IS NOT NULL;
COMMIT;
PRAGMA user_version = 2;
