import uuid

from fastapi import APIRouter, Request

from app.errors import APIError
from app.services.auth import user_claims_from_request

router = APIRouter()


@router.get("/auth/me")
def me(request: Request):
    claims = user_claims_from_request(request, required=True)
    try:
        uid = str(uuid.UUID(str(claims["sub"])))
    except (ValueError, TypeError):
        raise APIError(401, "AUTH_INVALID", "That session is not valid.") from None

    db = request.app.state.db
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, display_name, units FROM profiles WHERE id = %s", (uid,))
            profile = cur.fetchone()
    meta = claims.get("user_metadata") or {}
    display_name = (
        (profile or {}).get("display_name")
        or meta.get("display_name")
        or meta.get("name")
        or ""
    )
    return {
        "id": uid,
        "email": claims.get("email"),
        "display_name": display_name,
        "units": (profile or {}).get("units", "cm"),
    }
