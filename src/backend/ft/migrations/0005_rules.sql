-- The rules of the user move from rules.json to here.
-- What the file has is brought by the app when it starts (ft/storage/sqlite_rules.py): SQL cannot read it.
ALTER TABLE rules ADD COLUMN bank TEXT;             -- only for what came from rules.json: it is read as part of what the app knows of that bank. NULL = a rule written in the app, or an answer
ALTER TABLE rules ADD COLUMN counter_name TEXT;     -- the account that the file said, while there is none with that name

ALTER TABLE people ADD COLUMN written TEXT;         -- how the bank writes the name that `label` takes the place of. NULL = only the answer about who pays

-- The only rule of rules.default.json: dividends that ImaginBank writes like a transfer.
INSERT INTO rules (id, direction, match, pattern, result, origin, bank) VALUES ('default-dividend', 'in', 'prefix', 'TRANSFER. EN DIV.', 'income', 'default', 'imaginbank');
