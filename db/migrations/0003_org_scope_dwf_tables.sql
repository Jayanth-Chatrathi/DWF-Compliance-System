-- Org-scopes dwf_jobs/dwf_chat_messages now that api/org.py's get_current_org
-- resolves org membership (PR #6, merged 2026-07-28). Also fixes a
-- pre-existing BCNF violation in dwf_chat_messages: user_id was functionally
-- dependent on job_id (every message for a job has the same owner) but
-- job_id was not a key of that table (id is), so user_id was duplicated
-- identically across every message in a job - visible directly in the data
-- (verified: all rows for a given job_id already share the same user_id).
-- Org/user ownership is now derived by joining to dwf_jobs.job_id instead of
-- being stored redundantly on every message row.

-- 1. dwf_jobs: add org_id. job_id is the primary key of this table, so any
--    new column here is trivially BCNF-safe - job_id alone determines it,
--    and job_id is already a candidate key.
alter table dwf_jobs add column if not exists org_id uuid references organizations (id);

-- Backfill from memberships. Assumes each existing job's uploader belonged to
-- exactly one org at backfill time - true for all data as of this migration
-- (single test account, single org). If a user has since joined a second org,
-- this picks their earliest membership; re-run manually for any row that
-- backfills to the wrong org before making org_id NOT NULL.
update dwf_jobs j
set org_id = m.org_id
from (
  select distinct on (user_id) user_id, org_id
  from memberships
  order by user_id, created_at
) m
where j.user_id = m.user_id
  and j.org_id is null;

-- Fails loudly if any row didn't backfill (uploader with no org membership at
-- all) - resolve that manually before re-running rather than silently
-- leaving org_id nullable.
alter table dwf_jobs alter column org_id set not null;

create index if not exists dwf_jobs_org_id_created_at_idx
  on dwf_jobs (org_id, created_at desc);

drop policy if exists "Users can read their own dwf_jobs" on dwf_jobs;
create policy "Org members can read their org's dwf_jobs"
  on dwf_jobs for select
  using (org_id in (select org_id from memberships where user_id = auth.uid()));

-- 2. dwf_chat_messages: drop the redundant user_id column (BCNF fix, see
--    header). Org-scoping is enforced via a join to dwf_jobs.job_id, both in
--    RLS (below) and in api/db.py's get_chat_history (PostgREST embedded
--    resource filter through the existing job_id FK).
drop policy if exists "Users can read their own dwf_chat_messages" on dwf_chat_messages;

alter table dwf_chat_messages drop column if exists user_id;

create policy "Org members can read their org's dwf_chat_messages"
  on dwf_chat_messages for select
  using (
    job_id in (
      select job_id from dwf_jobs
      where org_id in (select org_id from memberships where user_id = auth.uid())
    )
  );
