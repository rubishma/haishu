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
