-- User-editable display title per job, auto-filled from the uploaded
-- filename (stripped of its .dwg extension) and renameable afterward via
-- PATCH /jobs/{job_id}/title. job_id is dwf_jobs' primary key, so title is
-- trivially BCNF-safe here, same as every other column on this table.

alter table dwf_jobs add column if not exists title text;

-- Backfill existing rows (title didn't exist before this migration) from
-- filename, stripping a trailing .dwg the same way the upload path does for
-- new rows, so old and new jobs look consistent in the UI.
update dwf_jobs
set title = regexp_replace(filename, '\.dwg$', '', 'i')
where title is null;

alter table dwf_jobs alter column title set not null;
