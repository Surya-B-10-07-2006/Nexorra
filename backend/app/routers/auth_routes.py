import uuid

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from app.errors import APIError
from app.services.auth import hash_password, make_token, user_id_from_request, verify_password

router = APIRouter()


class SignUpBody(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: str
    password: str = Field(min_length=6, max_length=128)


class LoginBody(BaseModel):
    email: str
    password: str


@router.post("/auth/signup")
def signup(body: SignUpBody, request: Request):
    email = body.email.strip().lower()
    if "@" not in email:
        raise APIError(400, "AUTH_INVALID", "Use a real email address.")
    db = request.app.state.db
    user_id = str(uuid.uuid4())
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM users WHERE email = %s", (email,))
            if cur.fetchone():
                raise APIError(409, "AUTH_EXISTS", "An account with that email already exists.")
            cur.execute(
                """
                INSERT INTO users (id, email, name, password_hash, units)
                VALUES (%s, %s, %s, %s, 'cm')
                RETURNING id, email, name
                """,
                (user_id, email, body.name.strip(), hash_password(body.password)),
            )
            user = cur.fetchone()
        conn.commit()
    uid = str(user["id"])
    return {"token": make_token(uid), "user": {"id": uid, "email": user["email"], "name": user["name"]}}


@router.post("/auth/login")
def login(body: LoginBody, request: Request):
    email = body.email.strip().lower()
    db = request.app.state.db
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, email, name, password_hash FROM users WHERE email = %s", (email,))
            user = cur.fetchone()
    if not user or not verify_password(body.password, user["password_hash"]):
        raise APIError(401, "AUTH_BAD", "Email or password is incorrect.")
    uid = str(user["id"])
    return {"token": make_token(uid), "user": {"id": uid, "email": user["email"], "name": user["name"]}}


@router.get("/auth/me")
def me(request: Request):
    uid = user_id_from_request(request)
    try:
        uid_str = str(uuid.UUID(str(uid)))
    except (ValueError, TypeError):
        raise APIError(401, "AUTH_REQUIRED", "That account no longer exists.") from None
    db = request.app.state.db
    with db.connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, email, name, units FROM users WHERE id = %s", (uid_str,))
            user = cur.fetchone()
    if not user:
        raise APIError(401, "AUTH_REQUIRED", "That account no longer exists.")
    return {
        "id": str(user["id"]),
        "email": user["email"],
        "name": user["name"],
        "units": user.get("units", "cm"),
    }
