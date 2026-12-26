-- Things done by hand. A form that is sent twice (a double tap, a retry with bad coverage) is saved once.
ALTER TABLE actions ADD COLUMN request_id TEXT;             -- made by the page when the form opens; NULL = the change did not come from a form
ALTER TABLE actions ADD COLUMN request_digest TEXT;         -- of what the form had: the same id with other data is not a retry
CREATE UNIQUE INDEX actions_request ON actions (request_id) WHERE request_id IS NOT NULL;
