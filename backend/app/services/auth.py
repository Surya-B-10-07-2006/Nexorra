from __future__ import annotations

import os
import time

from fastapi import Request
import httpx
import jwt

from app.errors import APIError

JWKS_TTL_SECONDS = 600
_jwks_cache: dict[str, tuple[float, jwt.PyJWKSet]] = {}


def clear_jwks_cache() -> None:
    _jwks_cache.clear()


def _supabase_url() -> str:
    url = os.environ.get("SUPABASE_URL", "").strip().rstrip("/")
    if not url:
        raise RuntimeError("SUPABASE_URL must be set")
    return url


def _fetch_jwks(supabase_url: str, force: bool = False) -> jwt.PyJWKSet:
    now = time.monotonic()
    cached = _jwks_cache.get(supabase_url)
    if not force and cached and (now - cached[0]) < JWKS_TTL_SECONDS:
        return cached[1]
    resp = httpx.get(f"{supabase_url}/auth/v1/.well-known/jwks.json", timeout=10.0)
    resp.raise_for_status()
    jwk_set = jwt.PyJWKSet.from_dict(resp.json())
    _jwks_cache[supabase_url] = (now, jwk_set)
    return jwk_set


def _verify_via_user_endpoint(supabase_url: str, token: str) -> dict:
    api_key = (
        os.environ.get("SUPABASE_PUBLISHABLE_KEY")
        or os.environ.get("SUPABASE_ANON_KEY")
        or os.environ.get("SUPABASE_SERVICE_ROLE_KEY")
        or ""
    ).strip()
    if not api_key:
        raise APIError(401, "AUTH_INVALID", "That session is not valid.")
    resp = httpx.get(
        f"{supabase_url}/auth/v1/user",
        headers={"Authorization": f"Bearer {token}", "apikey": api_key},
        timeout=10.0,
    )
    if resp.status_code != 200:
        raise APIError(401, "AUTH_INVALID", "That session is not valid.")
    data = resp.json()
    uid = data.get("id")
    if not uid:
        raise APIError(401, "AUTH_INVALID", "That session is not valid.")
    return {"sub": str(uid), "email": data.get("email"), "user_metadata": data.get("user_metadata") or {}}


def verify_supabase_token(token: str) -> dict:
    supabase_url = _supabase_url()
    try:
        header = jwt.get_unverified_header(token)
        kid = header.get("kid")
        jwk_set = _fetch_jwks(supabase_url)
        matching = [k for k in jwk_set.keys if not kid or k.key_id == kid]
        if not matching and kid:
            jwk_set = _fetch_jwks(supabase_url, force=True)
            matching = [k for k in jwk_set.keys if k.key_id == kid]
        if matching:
            return jwt.decode(
                token,
                matching[0].key,
                algorithms=["RS256", "ES256"],
                audience="authenticated",
                options={"require": ["exp", "sub"]},
            )
    except (
        jwt.ExpiredSignatureError,
        jwt.InvalidAudienceError,
        jwt.InvalidSignatureError,
        jwt.MissingRequiredClaimError,
    ) as exc:
        raise APIError(401, "AUTH_INVALID", "That session is not valid.") from exc
    except (jwt.PyJWTError, httpx.HTTPError):
        pass

    try:
        return _verify_via_user_endpoint(supabase_url, token)
    except httpx.HTTPError as exc:
        raise APIError(401, "AUTH_INVALID", "That session is not valid.") from exc


def user_claims_from_request(request: Request, required: bool = True) -> dict | None:
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        if required:
            raise APIError(401, "AUTH_REQUIRED", "Sign in and send a Bearer token.")
        return None
    token = header[7:].strip()
    if not token:
        if required:
            raise APIError(401, "AUTH_REQUIRED", "Sign in and send a Bearer token.")
        return None
    return verify_supabase_token(token)


def user_id_from_request(request: Request, required: bool = True) -> str | None:
    claims = user_claims_from_request(request, required=required)
    if not claims:
        return None
    return str(claims["sub"])


def owns(doc: dict | None, user_id: str | None) -> bool:
    if not doc:
        return False
    owner = doc.get("user_id")
    if owner is None:
        return False
    return user_id is not None and str(owner) == str(user_id)
