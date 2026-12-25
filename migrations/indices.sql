CREATE INDEX CONCURRENTLY IF NOT EXISTS dbmx_hist ON public.web_quote_groups(company_id,updated_at DESC,id DESC);
CREATE INDEX CONCURRENTLY IF NOT EXISTS dbmx_recent ON public.web_quotes(company_id,created_at DESC,id DESC);
CREATE INDEX CONCURRENTLY IF NOT EXISTS dbmx_board ON public.web_accepted_quotes(company_id,updated_at DESC,selected_at DESC,group_id DESC);
CREATE INDEX CONCURRENTLY IF NOT EXISTS dbmx_activity ON public.web_quote_activities(company_id,id DESC);
