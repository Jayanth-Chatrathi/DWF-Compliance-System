-- org_id was added to dwf_jobs directly against the shared Supabase project
-- (no migration checked in for it) once org-membership resolution landed
-- (api/org.py's get_current_org, via the memberships table). This migration
-- documents that change for anyone provisioning a fresh database.
--
-- Supersedes 0001's comment that dwf_jobs deliberately had no org_id because
-- "this backend has no org-membership resolution yet" - it does now.

alter table dwf_jobs
  add column if not exists org_id uuid not null;

create index if not exists dwf_jobs_org_id_created_at_idx
  on dwf_jobs (org_id, created_at desc);
