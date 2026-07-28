from __future__ import annotations

import os
from functools import lru_cache
from typing import Any

from supabase import Client, create_client


@lru_cache(maxsize=1)
def _get_client() -> Client | None:
    """Service-role Supabase client for backend writes/reads (bypasses RLS).

    Returns None when Postgres persistence isn't configured, so callers can
    fall back to filesystem-only behavior in local dev without Supabase set up.
    """
    url = os.getenv("SUPABASE_URL", "")
    service_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    if not url or not service_key:
        return None
    return create_client(url, service_key)


def is_configured() -> bool:
    return _get_client() is not None


def upsert_job(
    job_id: str,
    user_id: str,
    org_id: str,
    filename: str,
    title: str,
    status: str,
    created_at: str,
    compliance_report: dict[str, Any] | None,
) -> None:
    client = _get_client()
    if client is None:
        return
    client.table("dwf_jobs").upsert(
        {
            "job_id": job_id,
            "user_id": user_id,
            "org_id": org_id,
            "filename": filename,
            "title": title,
            "status": status,
            "created_at": created_at,
            "compliance_report": compliance_report,
        }
    ).execute()


def list_jobs(org_id: str) -> list[dict[str, Any]]:
    """All jobs uploaded by anyone in this org, newest first - org-wide
    scan history, not just the requesting user's own uploads."""
    client = _get_client()
    if client is None:
        return []
    resp = (
        client.table("dwf_jobs")
        .select("job_id,filename,title,status,created_at,compliance_report")
        .eq("org_id", org_id)
        .order("created_at", desc=True)
        .execute()
    )
    return resp.data or []


def update_job_title(job_id: str, org_id: str, title: str) -> bool:
    """Renames a job. Scoped to org_id so a request can't rename a job it
    doesn't own. Returns False (no-op) if the job doesn't exist in this org
    or Postgres isn't configured - callers fall back to the local
    job_meta.json title in that case."""
    client = _get_client()
    if client is None:
        return False
    resp = (
        client.table("dwf_jobs")
        .update({"title": title})
        .eq("job_id", job_id)
        .eq("org_id", org_id)
        .execute()
    )
    return bool(resp.data)


def get_compliance_report(job_id: str, org_id: str) -> dict[str, Any] | None:
    client = _get_client()
    if client is None:
        return None
    resp = (
        client.table("dwf_jobs")
        .select("compliance_report")
        .eq("job_id", job_id)
        .eq("org_id", org_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    return resp.data[0].get("compliance_report")


def append_chat_message(job_id: str, role: str, content: str) -> None:
    """No user_id/org_id column here by design: both are already determined
    by job_id via dwf_jobs, and job_id is not a key of this table, so storing
    them again would duplicate the same value across every message in a job
    (a BCNF violation - this table used to do exactly that). Org/user
    ownership is enforced by the caller (job_id was already resolved against
    the requester's org before this is called) and looked up via join when
    reading, see get_chat_history."""
    client = _get_client()
    if client is None:
        return
    client.table("dwf_chat_messages").insert(
        {"job_id": job_id, "role": role, "content": content}
    ).execute()


def get_chat_history(job_id: str, org_id: str) -> list[dict[str, Any]]:
    """Scoped to org via a PostgREST embedded-resource filter through the
    job_id -> dwf_jobs foreign key, rather than a stored org_id column on
    this table (see append_chat_message)."""
    client = _get_client()
    if client is None:
        return []
    resp = (
        client.table("dwf_chat_messages")
        .select("role,content,created_at,dwf_jobs!inner(org_id)")
        .eq("job_id", job_id)
        .eq("dwf_jobs.org_id", org_id)
        .order("created_at")
        .execute()
    )
    return resp.data or []


def get_job_org(job_id: str) -> str | None:
    """Which org a job belongs to, for authorizing requests against a job_id
    that don't already carry a trusted org_id (e.g. chat, which only takes
    job_id in the URL)."""
    client = _get_client()
    if client is None:
        return None
    resp = client.table("dwf_jobs").select("org_id").eq("job_id", job_id).limit(1).execute()
    if not resp.data:
        return None
    return resp.data[0].get("org_id")
