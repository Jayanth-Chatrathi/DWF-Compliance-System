from __future__ import annotations

from fastapi import Depends, Header, HTTPException

from . import db
from .auth import get_current_user


def get_current_org(
    user: dict = Depends(get_current_user),
    x_org_id: str | None = Header(default=None, alias="X-Org-Id"),
) -> str:
    """Resolves which organization the current request is acting on behalf of.

    - If the user belongs to exactly one org, that org is used automatically.
    - If the user belongs to multiple orgs, the frontend must send an
      X-Org-Id header specifying which one; this must match one the user
      actually belongs to.
    - If the user belongs to zero orgs, the request is rejected — org
      creation/assignment hasn't happened for this user yet.
    """
    client = db._get_client()
    if client is None:
        raise HTTPException(status_code=500, detail="Database not configured on the server")

    user_id = user.get("sub")
    resp = (
        client.table("memberships")
        .select("org_id")
        .eq("user_id", user_id)
        .execute()
    )
    org_ids = [row["org_id"] for row in (resp.data or [])]

    if not org_ids:
        raise HTTPException(
            status_code=403,
            detail="This account isn't assigned to an organization yet.",
        )

    if len(org_ids) == 1:
        return org_ids[0]

    if not x_org_id:
        raise HTTPException(
            status_code=400,
            detail="This account belongs to multiple organizations — specify X-Org-Id header.",
        )

    if x_org_id not in org_ids:
        raise HTTPException(status_code=403, detail="Not a member of the specified organization.")

    return x_org_id