-- The banks that the user teaches: which column of their CSV is each thing.
CREATE TABLE statement_formats (
    id         TEXT PRIMARY KEY NOT NULL,       -- what accounts.bank keeps for its accounts
    name       TEXT NOT NULL CHECK (trim(name) <> ''),
    created_at TEXT NOT NULL,
    removed_at TEXT                             -- it reads nothing any more, and can be brought back
) STRICT;

-- The files of a bank can have more than one structure: the web and the phone, or before and after a change.
CREATE TABLE statement_layouts (
    id         TEXT PRIMARY KEY NOT NULL,
    format_id  TEXT NOT NULL REFERENCES statement_formats (id),
    signature  TEXT NOT NULL UNIQUE,            -- what it is recognised by: a structure is of one bank only
    spec       TEXT NOT NULL CHECK (json_valid(spec)),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
) STRICT;
CREATE INDEX statement_layouts_format ON statement_layouts (format_id);

-- Hash of the row as the bank wrote it, and its number among the equal ones. With it a row is still the same one after the
-- user corrects what each column is. NULL for the readers of the app, whose way of reading never changes.
ALTER TABLE statement_lines ADD COLUMN raw_key TEXT;
CREATE INDEX statement_lines_raw ON statement_lines (account_id, raw_key) WHERE raw_key IS NOT NULL;
