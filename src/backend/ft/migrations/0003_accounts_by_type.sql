-- Accounts are known by their type, bank and id, and not by their name. From here on any of them can be renamed.
-- What the name decided until now is written in the row. Nothing else changes, and what already has a value keeps it.
UPDATE accounts SET bank = CASE name WHEN 'Revolut' THEN 'revolut' WHEN 'ImaginBank' THEN 'imaginbank' ELSE 'trade_republic' END
WHERE bank IS NULL AND name IN ('Revolut', 'ImaginBank', 'Trade Republic');

UPDATE accounts SET type = 'investment' WHERE name = 'Trade Republic - Wallet';

UPDATE accounts SET cash_account_id = (SELECT id FROM accounts WHERE name = 'Trade Republic')
WHERE name = 'Trade Republic - Wallet' AND cash_account_id IS NULL;
