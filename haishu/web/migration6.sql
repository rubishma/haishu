-- Immutable source segments. Only the final, checked preview may set batch_id.
CREATE TABLE IF NOT EXISTS large_uploads(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant text NOT NULL, shop text NOT NULL,
 actor text NOT NULL REFERENCES members, signature text NOT NULL, manifest jsonb NOT NULL,
 batch_id bigint, created timestamptz NOT NULL DEFAULT clock_timestamp(),
 UNIQUE(tenant,shop,actor,signature),
 FOREIGN KEY(tenant,shop,batch_id) REFERENCES imports(tenant,shop,id));
CREATE INDEX IF NOT EXISTS large_by_batch ON large_uploads(tenant,shop,batch_id);
CREATE TABLE IF NOT EXISTS large_parts(
 upload_id bigint REFERENCES large_uploads, name text NOT NULL, part int NOT NULL CHECK(part>=0),
 digest text NOT NULL, raw bytea NOT NULL CHECK(octet_length(raw) BETWEEN 1 AND 1048576),
 PRIMARY KEY(upload_id,name,part));
GRANT SELECT,INSERT ON large_uploads,large_parts TO hs_app;
GRANT UPDATE(batch_id) ON large_uploads TO hs_app;
GRANT USAGE ON SEQUENCE large_uploads_id_seq TO hs_app;
INSERT INTO schema_migrations(version) VALUES(6) ON CONFLICT DO NOTHING;
