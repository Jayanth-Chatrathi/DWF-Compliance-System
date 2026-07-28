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
            "status": status,
            "created_at": created_at,
            "compliance_report": compliance_report,
        }
    ).execute()


def list_jobs(user_id: str) -> list[dict[str, Any]]:
    client = _get_client()
    if client is None:
        return []
    resp = (
        client.table("dwf_jobs")
        .select("job_id,filename,status,created_at,compliance_report")
        .eq("user_id", user_id)
        .order("created_at", desc=True)
        .execute()
    )
    return resp.data or []


def get_compliance_report(job_id: str, user_id: str) -> dict[str, Any] | None:
    client = _get_client()
    if client is None:
        return None
    resp = (
        client.table("dwf_jobs")
        .select("compliance_report")
        .eq("job_id", job_id)
        .eq("user_id", user_id)
        .limit(1)
        .execute()
    )
    if not resp.data:
        return None
    return resp.data[0].get("compliance_report")


def append_chat_message(job_id: str, user_id: str, role: str, content: str) -> None:
    client = _get_client()
    if client is None:
        return
    client.table("dwf_chat_messages").insert(
        {"job_id": job_id, "user_id": user_id, "role": role, "content": content}
    ).execute()


def get_chat_history(job_id: str, user_id: str) -> list[dict[str, Any]]:
    client = _get_client()
    if client is None:
        return []
    resp = (
        client.table("dwf_chat_messages")
        .select("role,content,created_at")
        .eq("job_id", job_id)
        .eq("user_id", user_id)
        .order("created_at")
        .execute()
    )
    return resp.data or []
