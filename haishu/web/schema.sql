-- Dedicated local database; installed by owner. The web role has no schema or ledger mutation rights.
REVOKE CREATE ON SCHEMA public FROM public;
CREATE TABLE IF NOT EXISTS members(
 name text PRIMARY KEY, tenant text NOT NULL, shop text NOT NULL,
 role text NOT NULL CHECK(role IN ('supervisor','finance','auditor','clerk')),
 password_hash text NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
 token text PRIMARY KEY, name text NOT NULL REFERENCES members, csrf text NOT NULL,
 expires timestamptz NOT NULL);
CREATE TABLE IF NOT EXISTS imports(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant text NOT NULL, shop text NOT NULL,
 account text NOT NULL, invoice text NOT NULL, as_of date NOT NULL, fingerprint text NOT NULL,
 status text NOT NULL CHECK(status IN ('preview','blocked','active','history')),
 creator text NOT NULL REFERENCES members, created timestamptz NOT NULL DEFAULT clock_timestamp(),
 parent_id bigint REFERENCES imports, payload jsonb NOT NULL, UNIQUE(tenant,shop,fingerprint),
 UNIQUE(tenant,shop,id));
CREATE UNIQUE INDEX IF NOT EXISTS one_active ON imports(tenant,shop,account,invoice) WHERE status='active';
CREATE TABLE IF NOT EXISTS documents(
 batch_id bigint REFERENCES imports, name text, raw bytea NOT NULL, PRIMARY KEY(batch_id,name));
CREATE TABLE IF NOT EXISTS jobs(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, tenant text NOT NULL, shop text NOT NULL,
 account text NOT NULL,invoice text NOT NULL,batch_id bigint NOT NULL,identity_key text NOT NULL,
 spec jsonb NOT NULL, owner text REFERENCES members, submitter text REFERENCES members,
 status text NOT NULL DEFAULT 'open' CHECK(status IN ('open','claimed','submitted','approved','excluded','partial','closed','frozen')),
 version integer NOT NULL DEFAULT 1 CHECK(version>0),created timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(tenant,shop,batch_id) REFERENCES imports(tenant,shop,id), UNIQUE(batch_id,identity_key),
 UNIQUE(tenant,shop,account,id));
CREATE TABLE IF NOT EXISTS acknowledgments(
 job_id bigint PRIMARY KEY, tenant text NOT NULL,shop text NOT NULL,account text NOT NULL,
 actor text NOT NULL REFERENCES members, receipt text NOT NULL,line text NOT NULL,basis text NOT NULL,
 accepted bigint NOT NULL CHECK(accepted>0), created timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(tenant,shop,account,job_id) REFERENCES jobs(tenant,shop,account,id),
 UNIQUE(tenant,account,receipt));
CREATE TABLE IF NOT EXISTS allocations(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, job_id bigint REFERENCES acknowledgments NOT NULL,
 tenant text NOT NULL,shop text NOT NULL,account text NOT NULL,
 credit text NOT NULL, proof text NOT NULL,amount_cents bigint NOT NULL CHECK(amount_cents>0),
 actor text NOT NULL REFERENCES members,created timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY(tenant,shop,account,job_id) REFERENCES jobs(tenant,shop,account,id),
 UNIQUE(tenant,account,credit), UNIQUE(tenant,account,proof));
CREATE TABLE IF NOT EXISTS reversals(
 allocation_id bigint PRIMARY KEY REFERENCES allocations,actor text NOT NULL REFERENCES members,
 note text NOT NULL CHECK(length(trim(note))>0),created timestamptz NOT NULL DEFAULT clock_timestamp());
CREATE TABLE IF NOT EXISTS audit(
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,tenant text NOT NULL,shop text NOT NULL,
 actor text NOT NULL REFERENCES members,action text NOT NULL,ticket_id bigint REFERENCES jobs,batch_id bigint REFERENCES imports,
 detail text NOT NULL,created timestamptz NOT NULL DEFAULT clock_timestamp(),snapshot jsonb NOT NULL);
CREATE INDEX IF NOT EXISTS audit_lookup ON audit(tenant,shop,id DESC);
CREATE INDEX IF NOT EXISTS audit_job ON audit(ticket_id,id DESC);
CREATE INDEX IF NOT EXISTS job_alloc ON allocations(job_id);
CREATE TABLE IF NOT EXISTS requests(
 actor text REFERENCES members, token text, fingerprint text NOT NULL, result jsonb NOT NULL,
 created timestamptz NOT NULL DEFAULT clock_timestamp(),PRIMARY KEY(actor,token));
CREATE OR REPLACE VIEW job_view AS
 SELECT j.*, a.accepted AS confirmed_cents,a.receipt,a.line,a.basis AS proof,
 totals.n AS applied_cents, a.accepted-totals.n AS outstanding_cents
 FROM jobs j LEFT JOIN acknowledgments a ON a.job_id=j.id
 CROSS JOIN LATERAL (SELECT coalesce(sum(x.amount_cents),0)::bigint AS n FROM allocations x
 LEFT JOIN reversals r ON r.allocation_id=x.id WHERE x.job_id=j.id AND r.allocation_id IS NULL) totals;
CREATE OR REPLACE FUNCTION protect_funds() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE s record;
BEGIN
 SELECT * INTO STRICT s FROM jobs WHERE id=NEW.job_id FOR UPDATE;
 IF NOT EXISTS (SELECT 1 FROM members WHERE name=NEW.actor AND tenant=s.tenant AND shop=s.shop)
     THEN RAISE EXCEPTION 'invalid actor' USING ERRCODE='23514'; END IF;
 IF TG_TABLE_NAME='acknowledgments' THEN
   IF s.status<>'submitted' OR s.submitter IS NULL OR NEW.actor=s.submitter OR
      (SELECT role FROM members WHERE name=NEW.actor)<>'supervisor' OR
      NEW.accepted<>(s.spec->>'cap_cents')::bigint THEN RAISE EXCEPTION 'invalid approval' USING ERRCODE='23514'; END IF;
 ELSE
   IF s.status NOT IN ('approved','partial') OR
      (SELECT role FROM members WHERE name=NEW.actor)<>'finance' OR
      NEW.amount_cents>(SELECT outstanding_cents FROM job_view WHERE id=NEW.job_id)
      THEN RAISE EXCEPTION 'invalid payment' USING ERRCODE='23514'; END IF;
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS check_ack ON acknowledgments;
CREATE TRIGGER check_ack BEFORE INSERT ON acknowledgments FOR EACH ROW EXECUTE FUNCTION protect_funds();
DROP TRIGGER IF EXISTS check_apply ON allocations;
CREATE TRIGGER check_apply BEFORE INSERT ON allocations FOR EACH ROW EXECUTE FUNCTION protect_funds();
CREATE OR REPLACE FUNCTION protect_reversal() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS (SELECT 1 FROM allocations a JOIN members m ON m.tenant=a.tenant AND m.shop=a.shop
     WHERE a.id=NEW.allocation_id AND m.name=NEW.actor AND m.role='finance')
     THEN RAISE EXCEPTION 'invalid reversal' USING ERRCODE='23514'; END IF;
 RETURN NEW;
END $$;
DROP TRIGGER IF EXISTS check_reverse ON reversals;
CREATE TRIGGER check_reverse BEFORE INSERT ON reversals FOR EACH ROW EXECUTE FUNCTION protect_reversal();
GRANT USAGE ON SCHEMA public TO hs_app;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO hs_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO hs_app;
GRANT INSERT, DELETE ON sessions TO hs_app;
GRANT INSERT ON imports,documents,jobs,acknowledgments,allocations,reversals,audit,requests TO hs_app;
GRANT UPDATE(status) ON imports TO hs_app;
GRANT UPDATE(owner,submitter,status,version,batch_id,spec) ON jobs TO hs_app;
