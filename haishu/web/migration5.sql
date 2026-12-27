-- Local rehearsal only. No URL, credentials or external connector.
CREATE TABLE IF NOT EXISTS sync_links(
 tenant text NOT NULL,shop text NOT NULL,job_id bigint PRIMARY KEY REFERENCES jobs,
 business_key text NOT NULL UNIQUE, operation text NOT NULL, version int NOT NULL,
 status text NOT NULL CHECK(status IN ('unknown','blocked','linked')),
 message text NOT NULL, updated timestamptz NOT NULL DEFAULT clock_timestamp());
-- Stand-in for a separate sheet: only this table owns the manually edited column.
CREATE TABLE IF NOT EXISTS mock_sheet(
 business_key text PRIMARY KEY,tenant text NOT NULL,shop text NOT NULL,
 operation text NOT NULL, version int NOT NULL, fields jsonb NOT NULL,
 note text NOT NULL DEFAULT '', writes int NOT NULL DEFAULT 1 CHECK(writes>0));
GRANT SELECT,INSERT ON sync_links,mock_sheet TO hs_app;
GRANT UPDATE(status,operation,version,message,updated) ON sync_links TO hs_app;
GRANT UPDATE(operation,version,fields,writes,note) ON mock_sheet TO hs_app;
INSERT INTO schema_migrations(version) VALUES (5) ON CONFLICT DO NOTHING;
