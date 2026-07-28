"""Password hashing (bcrypt) and stateless sessions (JWT)."""
import os
import time

import bcrypt
import jwt
from fastapi import Header, HTTPException

JWT_SECRET = os.getenv("AGENTTRACE_JWT_SECRET", "agenttrace-dev-only-secret-set-AGENTTRACE_JWT_SECRET-in-prod")
TOKEN_TTL = 7 * 86400


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, pw_hash: str) -> bool:
    return bcrypt.checkpw(password.encode(), pw_hash.encode())


def make_token(user_id: str, email: str) -> str:
    payload = {"sub": user_id, "email": email, "exp": int(time.time()) + TOKEN_TTL}
    return jwt.encode(payload, JWT_SECRET, algorithm="HS256")


def user_from_token(authorization: str | None) -> dict | None:
    if not authorization or not authorization.startswith("Bearer "):
        return None
    try:
        payload = jwt.decode(authorization.removeprefix("Bearer "),
                             JWT_SECRET, algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return {"id": payload["sub"], "email": payload["email"]}


def current_user(authorization: str | None = Header(None)) -> dict:
    """FastAPI dependency: routes that require a logged-in user."""
    user = user_from_token(authorization)
    if not user:
        raise HTTPException(401, "login required")
    return user
