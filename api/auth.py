from __future__ import annotations

import os

import jwt
from fastapi import Header, HTTPException
from jwt import PyJWKClient

_jwk_client: PyJWKClient | None = None


def _get_jwk_client() -> PyJWKClient:
    global _jwk_client
    if _jwk_client is None:
        supabase_url = os.getenv("SUPABASE_URL", "")
        if not supabase_url:
            raise HTTPException(status_code=500, detail="SUPABASE_URL is not configured on the server")
        jwks_url = f"{supabase_url}/auth/v1/.well-known/jwks.json"
        _jwk_client = PyJWKClient(jwks_url)
    return _jwk_client


def get_current_user(authorization: str | None = Header(None)) -> dict:
    """Verifies the Supabase JWT sent from the frontend and returns its payload
    (contains at least: sub = user id, email = user email)."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing or invalid Authorization header")

    token = authorization.split(" ", 1)[1]
    jwk_client = _get_jwk_client()

    try:
        signing_key = jwk_client.get_signing_key_from_jwt(token)
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["ES256"],
            audience="authenticated",
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=401, detail=f"Invalid or expired token: {exc}")

    return payload