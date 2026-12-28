-- Derived from immutable imports. Never part of the logical backup.
-- Bootstrap backfills existing rows. COPY on restore fires the same trigger.
CREATE TABLE IF NOT EXISTS public.import_briefs (
    batch_id bigint PRIMARY KEY REFERENCES public.imports(id) ON DELETE CASCADE,
    summary jsonb, issues jsonb, blocked jsonb, version text, revision jsonb, large boolean NOT NULL
);
REVOKE ALL ON public.import_briefs FROM PUBLIC,hs_app;
GRANT SELECT ON public.import_briefs TO hs_app;

CREATE OR REPLACE FUNCTION public.project_import(p_id bigint,p jsonb)
RETURNS public.import_briefs LANGUAGE sql IMMUTABLE SET search_path=pg_catalog AS $$
    SELECT p_id,p->'summary',p->'issues',p->'blocked',p->>'version',p->'revision',
           COALESCE(p->'large'='true'::jsonb,false);
$$;
CREATE OR REPLACE FUNCTION public.cache_import_brief()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    INSERT INTO public.import_briefs SELECT * FROM public.project_import(NEW.id,NEW.payload);
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.cache_import_brief() FROM PUBLIC,hs_app;
DROP TRIGGER IF EXISTS cache_brief ON public.imports;
CREATE TRIGGER cache_brief AFTER INSERT ON public.imports
    FOR EACH ROW EXECUTE FUNCTION public.cache_import_brief();

INSERT INTO public.import_briefs
SELECT p.* FROM public.imports i
CROSS JOIN LATERAL public.project_import(i.id,i.payload) p
WHERE NOT EXISTS (SELECT 1 FROM public.import_briefs b WHERE b.batch_id=i.id)
ON CONFLICT (batch_id) DO NOTHING;

CREATE INDEX IF NOT EXISTS imports_scope_newest ON public.imports(tenant,shop,id DESC);
CREATE INDEX IF NOT EXISTS preview_replays ON public.tasks(tenant,shop,signature,id DESC)
    WHERE kind='preview' AND status='done';

-- Active ticket cursor. All aggregates remain scoped to the authenticated shop.
CREATE INDEX IF NOT EXISTS jobs_scope_cursor ON public.jobs(tenant,shop,id DESC)
    INCLUDE(batch_id,status,owner);

-- Rebuildable projection only. COPY of immutable imports runs the same trigger.
-- Empty parcel is reserved for header/control/rates, never an input parcel.
CREATE TABLE IF NOT EXISTS public.ticket_evidence(
    batch_id bigint REFERENCES public.imports(id) ON DELETE CASCADE,
    parcel text NOT NULL, data jsonb NOT NULL, PRIMARY KEY(batch_id,parcel)
);
REVOKE ALL ON public.ticket_evidence FROM PUBLIC,hs_app;
GRANT SELECT ON public.ticket_evidence TO hs_app;

CREATE OR REPLACE FUNCTION public.index_ticket_evidence(bid bigint,p jsonb)
RETURNS void LANGUAGE plpgsql SET search_path=pg_catalog AS $$
BEGIN
    INSERT INTO public.ticket_evidence VALUES (bid,'',
        (p-ARRAY['tables','results','tickets']) || jsonb_build_object(
        'tables',(p->'tables')-ARRAY['orders','items','parcels','invoice'],
        'results',(p->'results')-ARRAY['charges','findings','fulfillment']));
    -- Preserve source order, even for orders split across multiple parcels.
    INSERT INTO public.ticket_evidence(batch_id,parcel,data)
    WITH links AS MATERIALIZED (
        SELECT DISTINCT item->>'parcel' parcel,item->>'order_id' oid,item->>'item' line
        FROM jsonb_array_elements(p#>'{tables,items}') item
    ), entries AS (
        SELECT obj->>'parcel' parcel,kind,obj,ord
        FROM (VALUES ('items',p#>'{tables,items}'),('parcels',p#>'{tables,parcels}'),
            ('invoice',p#>'{tables,invoice}'),('charges',p#>'{results,charges}'),
            ('findings',p#>'{results,findings}'),('tickets',p->'tickets')) src(kind,rows_json)
        CROSS JOIN LATERAL jsonb_array_elements(rows_json) WITH ORDINALITY a(obj,ord)
        UNION ALL
        SELECT l.parcel,kind,obj,ord
        FROM (VALUES ('orders',p#>'{tables,orders}'),('fulfillment',p#>'{results,fulfillment}')) src(kind,rows_json)
        CROSS JOIN LATERAL jsonb_array_elements(rows_json) WITH ORDINALITY a(obj,ord)
        JOIN links l ON (l.oid,l.line)=(obj->>'order_id',obj->>'item')
    ), grouped AS (
        SELECT parcel,kind,jsonb_agg(obj ORDER BY ord) records FROM entries GROUP BY parcel,kind
    )
    SELECT bid,parcel,jsonb_object_agg(kind,records) FROM grouped GROUP BY parcel;
END $$;
REVOKE ALL ON FUNCTION public.index_ticket_evidence(bigint,jsonb) FROM PUBLIC,hs_app;

CREATE OR REPLACE FUNCTION public.on_ticket_evidence()
RETURNS trigger LANGUAGE plpgsql SECURITY DEFINER SET search_path=pg_catalog AS $$
BEGIN
    IF NEW.payload->'large'='true'::jsonb THEN
        PERFORM public.index_ticket_evidence(NEW.id,NEW.payload);
    END IF;
    RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.on_ticket_evidence() FROM PUBLIC,hs_app;
DROP TRIGGER IF EXISTS add_ticket_evidence ON public.imports;
CREATE TRIGGER add_ticket_evidence AFTER INSERT ON public.imports
    FOR EACH ROW EXECUTE FUNCTION public.on_ticket_evidence();

-- Never rebuild a completed batch on a normal restart.
SELECT public.index_ticket_evidence(i.id,i.payload)
FROM public.imports i JOIN public.import_briefs p ON p.batch_id=i.id
WHERE p.large AND NOT EXISTS (SELECT 1 FROM public.ticket_evidence e
    WHERE e.batch_id=i.id AND e.parcel='');
