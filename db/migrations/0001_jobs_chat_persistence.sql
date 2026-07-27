-- Account-wide persistence: durable job records + chat history.
-- Raw pipeline artifacts (dxf_semantic.json, cad_model.json, etc.) stay as
-- temporary local files under data/jobs/{job_id}/ and are never written here —
-- only the small compliance_report.json (a few KB) is persisted per job.
-- Written to by the backend using the Supabase service_role key (bypasses RLS),
-- never by the frontend directly.
--
-- Named dwf_jobs / dwf_chat_messages (not jobs / chat_messages) because this
-- project already has an org-scoped `jobs` table (org_id, created_by, RLS via
-- auth_user_org_ids()) owned by the auth/org side. That table's org_id is
-- NOT NULL and this backend has no org-membership resolution yet, so this is
-- a separate table for now - migrate into the unified jobs table once org_id
-- assignment for DWF uploads is settled with whoever owns that system.

create table if not exists dwf_jobs (
  job_id text primary key,
  user_id uuid not null,
  filename text not null,
  status text not null,
  created_at timestamptz not null default now(),
  compliance_report jsonb
);

create index if not exists dwf_jobs_user_id_created_at_idx
  on dwf_jobs (user_id, created_at desc);

alter table dwf_jobs enable row level security;

create policy "Users can read their own dwf_jobs"
  on dwf_jobs for select
  using (auth.uid() = user_id);

create table if not exists dwf_chat_messages (
  id bigint generated always as identity primary key,
  job_id text not null references dwf_jobs (job_id) on delete cascade,
  user_id uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  created_at timestamptz not null default now()
);

create index if not exists dwf_chat_messages_job_id_created_at_idx
  on dwf_chat_messages (job_id, created_at);

alter table dwf_chat_messages enable row level security;

create policy "Users can read their own dwf_chat_messages"
  on dwf_chat_messages for select
  using (auth.uid() = user_id);
