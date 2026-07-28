-- The 0001 migration created dwf_jobs / dwf_chat_messages with RLS select
-- policies for authenticated users, but never granted base table privileges
-- to service_role. RLS bypass (service_role's normal behavior) does not
-- imply a GRANT - Postgres still checks table-level privileges first, which
-- is why the backend (api/db.py, using SUPABASE_SERVICE_ROLE_KEY) got
-- "permission denied for table dwf_jobs" (42501) on every upsert.

grant select, insert, update on public.dwf_jobs to service_role;
grant select, insert, update on public.dwf_chat_messages to service_role;
grant usage, select on all sequences in schema public to service_role;
