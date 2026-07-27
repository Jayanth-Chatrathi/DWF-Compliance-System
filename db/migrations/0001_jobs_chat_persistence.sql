-- Account-wide persistence: durable job records + chat history.
-- Raw pipeline artifacts (dxf_semantic.json, cad_model.json, etc.) stay as
-- temporary local files under data/jobs/{job_id}/ and are never written here —
-- only the small compliance_report.json (a few KB) is persisted per job.
-- Written to by the backend using the Supabase service_role key (bypasses RLS),
-- never by the frontend directly.

create table if not exists jobs (
  job_id text primary key,
  user_id uuid not null,
  filename text not null,
  status text not null,
  created_at timestamptz not null default now(),
  compliance_report jsonb
);

create index if not exists jobs_user_id_created_at_idx
  on jobs (user_id, created_at desc);

alter table jobs enable row level security;

create policy "Users can read their own jobs"
  on jobs for select
  using (auth.uid() = user_id);

create table if not exists chat_messages (
  id bigint generated always as identity primary key,
  job_id text not null references jobs (job_id) on delete cascade,
  user_id uuid not null,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  created_at timestamptz not null default now()
);

create index if not exists chat_messages_job_id_created_at_idx
  on chat_messages (job_id, created_at);

alter table chat_messages enable row level security;

create policy "Users can read their own chat messages"
  on chat_messages for select
  using (auth.uid() = user_id);
