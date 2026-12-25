BEGIN;
SET LOCAL lock_timeout='3s';
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['web_quotes','web_quote_commercial','web_accepted_quotes','web_quote_groups','web_quote_activities','web_flight_registry'] LOOP
 EXECUTE format('DROP TRIGGER IF EXISTS dbm_revision ON public.%I', t);
 END LOOP;
END $$;
COMMIT;
