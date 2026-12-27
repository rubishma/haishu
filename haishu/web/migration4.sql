-- Run in the same transaction as schema bootstrap. Only the copied QA database may be upgraded.
CREATE TABLE IF NOT EXISTS schema_migrations(version integer PRIMARY KEY, applied_at timestamptz NOT NULL DEFAULT now());
DO $$
BEGIN
 IF EXISTS (SELECT 1 FROM schema_migrations WHERE version>5) THEN
   RAISE EXCEPTION 'unsupported newer schema';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version=4) THEN
   ALTER TABLE acknowledgments ADD CONSTRAINT receipt_shop UNIQUE(tenant,shop,account,receipt);
   ALTER TABLE allocations ADD CONSTRAINT credit_shop UNIQUE(tenant,shop,account,credit);
   ALTER TABLE allocations ADD CONSTRAINT proof_shop UNIQUE(tenant,shop,account,proof);
   ALTER TABLE acknowledgments DROP CONSTRAINT IF EXISTS acknowledgments_tenant_account_receipt_key;
   ALTER TABLE allocations DROP CONSTRAINT IF EXISTS allocations_tenant_account_credit_key;
   ALTER TABLE allocations DROP CONSTRAINT IF EXISTS allocations_tenant_account_proof_key;
   DELETE FROM sessions;
   INSERT INTO schema_migrations(version) VALUES(4);
 END IF;
END $$;
CREATE TABLE IF NOT EXISTS tasks(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 tenant text NOT NULL,shop text NOT NULL,actor text NOT NULL REFERENCES members,
 kind text NOT NULL CHECK(kind IN ('preview','publish')),
 status text NOT NULL DEFAULT 'queued' CHECK(status IN ('queued','running','retry','failed','done')),
 token text NOT NULL,signature text NOT NULL,payload jsonb NOT NULL,
 attempts integer NOT NULL DEFAULT 0,lease text,lease_until timestamptz,next_at timestamptz NOT NULL DEFAULT now(),
 last_error text NOT NULL DEFAULT '',http_code integer,batch_id bigint,
 created timestamptz NOT NULL DEFAULT clock_timestamp(),updated timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(tenant,shop,batch_id) REFERENCES imports(tenant,shop,id),
 UNIQUE(actor,token));
CREATE INDEX IF NOT EXISTS task_ready ON tasks(status,next_at,id);
CREATE TABLE IF NOT EXISTS worker_health(id integer PRIMARY KEY,heartbeat timestamptz NOT NULL);
REVOKE ALL ON schema_migrations FROM hs_app;
GRANT SELECT,INSERT ON tasks,worker_health TO hs_app;
GRANT UPDATE(heartbeat) ON worker_health TO hs_app;
GRANT UPDATE(status,attempts,lease,lease_until,next_at,last_error,http_code,batch_id,updated) ON tasks TO hs_app;
GRANT USAGE ON SEQUENCE tasks_id_seq TO hs_app;
