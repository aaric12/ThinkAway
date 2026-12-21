import asyncio
import hashlib
import re
import secrets
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field, SecretStr, field_validator

from common.config import settings

from .db import query

router = APIRouter(prefix="/api")
hasher = PasswordHasher(time_cost=3, memory_cost=32768, parallelism=1)
COOKIE = "__Host-thinkaway" if settings.COOKIE_SECURE else "thinkaway_session"
LIFETIME = 7 * 86400


class Profile(BaseModel):
    name: str = Field(min_length=1, max_length=80)

    @field_validator("name")
    @classmethod
    def validate_name(cls, v):
        if not v.strip() or not v.isprintable():
            raise ValueError("Invalid name")
        return v.strip()


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: SecretStr

    @field_validator("email")
    @classmethod
    def validate_email(cls, v):
        v = v.strip().lower()
        if (
            not re.fullmatch(r"[^@\s]+@[^@\s.]+(?:\.[^@\s.]+)+", v)
            or not v.isprintable()
        ):
            raise ValueError("Invalid email")
        return v

    @field_validator("password")
    @classmethod
    def validate_password(cls, v):
        if (
            not 12 <= len(v.get_secret_value()) <= 128
            or not v.get_secret_value().strip()
        ):
            raise ValueError("Invalid password")
        return v


class Registration(Profile, Credentials):
    pass


def digest(value):
    return hashlib.sha256(value.encode()).digest()


async def throttle(request, email, action):
    # Shared across workers and restarts. Store opaque counters, never raw email or IP.
    for key, limit in [
        (request.client.host if request.client else "unknown", 60),
        (email, 8),
    ]:
        row = await query(
            request.app,
            """INSERT INTO ta_attempts AS a VALUES (%s,1,now()+interval '10 minutes')
        ON CONFLICT(bucket) DO UPDATE SET
        attempts=CASE WHEN a.expires_at<=now() THEN 1 ELSE a.attempts+1 END,
        expires_at=CASE WHEN a.expires_at<=now() THEN now()+interval '10 minutes' ELSE a.expires_at END
        RETURNING attempts""",
            (digest(action + key),),
        )
        if row["attempts"] > limit:
            raise HTTPException(429, "Too many attempts. Try again later.")
    await query(request.app, "DELETE FROM ta_attempts WHERE expires_at<=now()")


async def current(request: Request):
    token = request.cookies.get(COOKIE)
    if token:
        return await query(
            request.app,
            """SELECT u.id,u.name,u.email FROM ta_users u
        JOIN ta_sessions s ON s.user_id=u.id WHERE s.digest=%s AND s.expires_at>now()""",
            (digest(token),),
        )


async def require_user(user=Depends(current)):
    if not user:
        raise HTTPException(401, "Sign in to continue.")
    return user


async def issue(request, response, user):
    token = secrets.token_urlsafe(32)
    async with request.app.state.pool.connection() as conn:
        await conn.execute(
            "DELETE FROM ta_sessions WHERE digest=%s OR expires_at<=now()",
            (digest(request.cookies.get(COOKIE, "")),),
        )
        await conn.execute(
            "INSERT INTO ta_sessions VALUES (%s,%s,now()+%s * interval '1 second')",
            (digest(token), user["id"], LIFETIME),
        )
    response.set_cookie(
        COOKIE,
        token,
        httponly=True,
        secure=settings.COOKIE_SECURE,
        samesite="lax",
        max_age=LIFETIME,
        path="/",
    )
    return {"user": user}


@router.get("/session")
async def session(user=Depends(current)):
    return {
        "user": user,
        "demo": settings.USE_MOCK_DATA or not settings.SERPAPI_KEY,
        "keyless": settings.USE_MOCK_DATA
        and settings.LLM_PROVIDER == "openai"
        and not settings.OPENAI_API_KEY,
    }


@router.post("/register", status_code=201)
async def register(body: Registration, request: Request, response: Response):
    await throttle(request, body.email, "register")
    async with request.app.state.hash_slots:
        encoded = await asyncio.to_thread(hasher.hash, body.password.get_secret_value())
    user = await query(
        request.app,
        """INSERT INTO ta_users(id,name,email,password_hash) VALUES (%s,%s,%s,%s)
        ON CONFLICT(email) DO NOTHING RETURNING id,name,email""",
        (uuid4(), body.name, body.email, encoded),
    )
    if not user:
        raise HTTPException(409, "Could not create an account with these details.")
    return await issue(request, response, user)


@router.post("/login")
async def login(body: Credentials, request: Request, response: Response):
    await throttle(request, body.email, "login")
    user = await query(
        request.app,
        "SELECT id,name,email,password_hash FROM ta_users WHERE email=%s",
        (body.email,),
    )
    encoded = user.pop("password_hash") if user else request.app.state.dummy_hash
    try:
        async with request.app.state.hash_slots:
            await asyncio.to_thread(
                hasher.verify, encoded, body.password.get_secret_value()
            )
    except VerificationError:
        user = None
    if not user:
        raise HTTPException(401, "Incorrect email or password.")
    return await issue(request, response, user)


@router.post("/logout")
async def logout(request: Request, response: Response):
    await query(
        request.app,
        "DELETE FROM ta_sessions WHERE digest=%s",
        (digest(request.cookies.get(COOKIE, "")),),
    )
    response.delete_cookie(
        COOKIE, path="/", secure=settings.COOKIE_SECURE, httponly=True, samesite="lax"
    )
    return {"user": None}


@router.patch("/account")
async def update(body: Profile, request: Request, user=Depends(require_user)):
    return {
        "user": await query(
            request.app,
            "UPDATE ta_users SET name=%s WHERE id=%s RETURNING id,name,email",
            (body.name, user["id"]),
        )
    }
