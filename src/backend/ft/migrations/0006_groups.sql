-- Groups of categories. A movement still points to a category: its group is the one of the category.
CREATE TABLE category_groups (
    id                   TEXT PRIMARY KEY NOT NULL,
    name                 TEXT NOT NULL UNIQUE CHECK (trim(name) <> ''),
    position             INTEGER NOT NULL DEFAULT 0,
    color                TEXT,                  -- keys of ft/looks.py; the page has the drawings
    icon                 TEXT,
    monthly_budget_minor INTEGER CHECK (monthly_budget_minor >= 0),     -- NULL = the sum of the ones of its categories
    archived_at          TEXT                   -- no category is in it then
) STRICT;

ALTER TABLE categories ADD COLUMN group_id TEXT REFERENCES category_groups (id);    -- NULL = in no group
ALTER TABLE categories ADD COLUMN position INTEGER NOT NULL DEFAULT 0;      -- inside its group. The ones that tie go by name
ALTER TABLE categories ADD COLUMN color TEXT;       -- NULL = the one that goes with its name, as until now. It is written when the name changes
ALTER TABLE categories ADD COLUMN icon TEXT;
CREATE INDEX categories_group ON categories (group_id) WHERE group_id IS NOT NULL;

-- The history can talk about groups. A CHECK cannot be changed, so the table is made again with the same rows.
CREATE TABLE action_steps_new (
    action_id TEXT NOT NULL REFERENCES actions (id) ON DELETE CASCADE,
    position  INTEGER NOT NULL,
    op        TEXT NOT NULL CHECK (op IN ('create', 'update', 'archive')),
    entity    TEXT NOT NULL CHECK (entity IN ('movement', 'account', 'account_identifier', 'category', 'category_group', 'trade',
                                              'rule', 'person', 'setting')),
    entity_id TEXT NOT NULL,
    before    TEXT CHECK (json_valid(before)),
    after     TEXT CHECK (json_valid(after)),
    PRIMARY KEY (action_id, position),
    CHECK (op <> 'update' OR (before IS NOT NULL AND after IS NOT NULL))
) STRICT;
INSERT INTO action_steps_new (action_id, position, op, entity, entity_id, before, after)
SELECT action_id, position, op, entity, entity_id, before, after FROM action_steps ORDER BY rowid;
DROP TABLE action_steps;
ALTER TABLE action_steps_new RENAME TO action_steps;
CREATE INDEX action_steps_entity ON action_steps (entity, entity_id);
