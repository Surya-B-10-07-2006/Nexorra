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
    if db.users.find_one({"email": email}):
        raise APIError(409, "AUTH_EXISTS", "An account with that email already exists.")
    user = {
        "_id": uuid.uuid4().hex,
        "email": email,
        "name": body.name.strip(),
        "password_hash": hash_password(body.password),
        "units": "cm",
    }
    db.users.insert_one(user)
    return {"token": make_token(user["_id"]), "user": {"id": user["_id"], "email": email, "name": user["name"]}}


@router.post("/auth/login")
def login(body: LoginBody, request: Request):
    email = body.email.strip().lower()
    user = request.app.state.db.users.find_one({"email": email})
    if not user or not verify_password(body.password, user["password_hash"]):
        raise APIError(401, "AUTH_BAD", "Email or password is incorrect.")
    return {"token": make_token(user["_id"]), "user": {"id": user["_id"], "email": email, "name": user["name"]}}


@router.get("/auth/me")
def me(request: Request):
    uid = user_id_from_request(request)
    user = request.app.state.db.users.find_one({"_id": uid})
    if not user:
        raise APIError(401, "AUTH_REQUIRED", "That account no longer exists.")
    return {"id": user["_id"], "email": user["email"], "name": user["name"], "units": user.get("units", "cm")}
