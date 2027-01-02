-- Lock Ledger's tables away from Supabase's public Data API.
--
-- Supabase publishes every table in the "public" schema through its REST API, and anyone holding the
-- project's anon key (meant to be public) can read a table whose Row Level Security is off. The Ledger
-- server doesn't use that API: it connects as the owner of the tables, which RLS doesn't restrict, so it
-- keeps working after this. Only the anon and authenticated roles lose access.
--
-- Run it in Supabase > SQL Editor before anything else if the project is restored. It changes no rows.

DO $$
DECLARE t record;
BEGIN
  FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
    EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t.tablename);
    EXECUTE format('REVOKE ALL ON public.%I FROM anon, authenticated', t.tablename);
  END LOOP;
END $$;

-- Tables made later start locked too.
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM anon, authenticated;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM anon, authenticated;

-- Check: every row should read rls = true, anon_select = false, authenticated_select = false.
SELECT c.relname AS table_name,
       c.relrowsecurity AS rls,
       has_table_privilege('anon', c.oid, 'SELECT') AS anon_select,
       has_table_privilege('authenticated', c.oid, 'SELECT') AS authenticated_select
FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
WHERE n.nspname = 'public' AND c.relkind = 'r'
ORDER BY 1;
