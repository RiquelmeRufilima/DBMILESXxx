-- Neon PostgreSQL. Executar primeiro em branch de teste sem tráfego.
BEGIN;
SET LOCAL lock_timeout = '3s';
CREATE TABLE IF NOT EXISTS public.dbm_versions(company_id bigint PRIMARY KEY, revision bigint NOT NULL);
CREATE OR REPLACE FUNCTION public.dbm_bump() RETURNS trigger LANGUAGE plpgsql SET search_path=pg_catalog,public AS $$
DECLARE a bigint; b bigint; k bigint;
BEGIN
 IF TG_TABLE_NAME = 'web_quote_commercial' THEN
   IF TG_OP <> 'INSERT' THEN SELECT company_id INTO a FROM public.web_quotes WHERE id=OLD.quote_id; END IF;
   IF TG_OP <> 'DELETE' THEN SELECT company_id INTO b FROM public.web_quotes WHERE id=NEW.quote_id; END IF;
 ELSE
   IF TG_OP <> 'INSERT' THEN a:=OLD.company_id; END IF;
   IF TG_OP <> 'DELETE' THEN b:=NEW.company_id; END IF;
 END IF;
 FOR k IN SELECT DISTINCT x FROM unnest(ARRAY[a,b]) x WHERE x IS NOT NULL ORDER BY x LOOP
   INSERT INTO public.dbm_versions VALUES(k,1) ON CONFLICT(company_id) DO UPDATE SET revision=dbm_versions.revision+1;
 END LOOP;
 RETURN NULL;
END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['web_quotes','web_quote_commercial','web_accepted_quotes','web_quote_groups','web_quote_activities','web_flight_registry'] LOOP
 EXECUTE format('DROP TRIGGER IF EXISTS dbm_revision ON public.%I', t);
 EXECUTE format('CREATE TRIGGER dbm_revision AFTER INSERT OR UPDATE OR DELETE ON public.%I FOR EACH ROW EXECUTE FUNCTION public.dbm_bump()', t);
 END LOOP;
END $$;
COMMIT;
