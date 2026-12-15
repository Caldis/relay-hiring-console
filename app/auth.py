import os
import secrets
from datetime import datetime, timedelta, timezone
from typing import Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict

router = APIRouter()
secret = os.getenv("JWT_SECRET") or secrets.token_urlsafe(48)
security = HTTPBearer(auto_error=False)
actors = ("editor", "reviewer")


def issue(user: str) -> str:
    if user not in actors:
        raise ValueError("Invalid demo actor")
    now = datetime.now(timezone.utc)
    return jwt.encode({"sub": user, "aud": "relay", "iss": "mock-5", "iat": now,
                       "exp": now + timedelta(hours=1)}, secret, algorithm="HS256")


def verify(token: str) -> str:
    try:
        data = jwt.decode(token, secret, algorithms=["HS256"], audience="relay", issuer="mock-5",
                          options={"require": ["sub", "exp", "iat"]})
    except jwt.PyJWTError as exc:
        raise ValueError("Invalid token") from exc
    if data["sub"] not in actors:
        raise ValueError("Invalid actor")
    return data["sub"]


def actor(credentials: HTTPAuthorizationCredentials | None = Depends(security)) -> str:
    if credentials:
        try:
            return verify(credentials.credentials)
        except ValueError:
            pass
    raise HTTPException(401, "请重新选择演示身份", headers={"WWW-Authenticate": "Bearer"})


class Login(BaseModel):
    model_config = ConfigDict(extra="forbid")
    user: Literal["editor", "reviewer"]


@router.post("/mock/login")
def login(body: Login):
    if os.getenv("DEMO_LOGIN", "1") != "1":
        raise HTTPException(403, "演示登录已关闭")
    return {"token": issue(body.user), "user": body.user}
