import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from fastapi import Request

from app.errors import APIError


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def _jwt_secret() -> str:
    secret = os.environ.get("JWT_SECRET", "")
    if len(secret) < 32:
        raise RuntimeError("JWT_SECRET must be set and at least 32 characters long")
    return secret


def make_token(user_id: str) -> str:
    secret = _jwt_secret()
    payload = {
        "sub": user_id,
        "exp": datetime.now(timezone.utc) + timedelta(days=7),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def user_id_from_request(request: Request, required: bool = True) -> str | None:
    header = request.headers.get("authorization", "")
    if not header.startswith("Bearer "):
        if required:
            raise APIError(401, "AUTH_REQUIRED", "Sign in and send a Bearer token.")
        return None
    secret = _jwt_secret()
    try:
        payload = jwt.decode(header[7:], secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise APIError(401, "AUTH_INVALID", "That session is not valid.") from exc
    return str(payload["sub"])


def owns(doc: dict | None, user_id: str | None) -> bool:
    if not doc:
        return False
    owner = doc.get("user_id")
    if owner is None:
        return True
    return user_id is not None and str(owner) == str(user_id)
