import asyncio
import hashlib
import re
import secrets
from typing import Annotated
from uuid import uuid4

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import AfterValidator, BaseModel, Field, SecretStr, field_validator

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


def nonblank(value: SecretStr) -> SecretStr:
    if not value.get_secret_value().strip():
        raise ValueError("Password cannot be blank")
    return value


# Existing credentials may predate the shorter limit.
ExistingPassword = Annotated[
    SecretStr, Field(min_length=6, max_length=128), AfterValidator(nonblank)
]
NewPassword = Annotated[
    SecretStr, Field(min_length=6, max_length=12), AfterValidator(nonblank)
]


class Credentials(BaseModel):
    email: str = Field(max_length=254)
    password: ExistingPassword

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


class Registration(Profile, Credentials):
    password: NewPassword


class PasswordChange(BaseModel):
    current_password: ExistingPassword
    new_password: NewPassword


def digest(value):
    return hashlib.sha256(value.encode()).digest()


async def increment(conn, key, daily=False):
    cur = await conn.execute(
        """INSERT INTO ta_attempts AS a VALUES (%s,1,
        CASE WHEN %s THEN (date_trunc('day',now() AT TIME ZONE 'UTC') + interval '1 day') AT TIME ZONE 'UTC'
        ELSE now()+interval '10 minutes' END)
        ON CONFLICT(bucket) DO UPDATE SET
        attempts=CASE WHEN a.expires_at<=now() THEN 1 ELSE a.attempts+1 END,
        expires_at=CASE WHEN a.expires_at<=now() THEN excluded.expires_at ELSE a.expires_at END
        RETURNING attempts""",
        (digest(key), daily),
    )
    return (await cur.fetchone())["attempts"]


async def throttle(request, email, action):
    # Shared across workers and restarts. Store opaque counters, never raw email or IP.
    register = action == "register"
    for key, limit in [
        (
            request.client.host if request.client else "unknown",
            (
                settings.REGISTER_IP_PER_10_MIN
                if register
                else settings.LOGIN_IP_PER_10_MIN
            ),
        ),
        (
            email,
            (
                settings.REGISTER_EMAIL_PER_10_MIN
                if register
                else settings.LOGIN_EMAIL_PER_10_MIN
            ),
        ),
    ]:
        async with request.app.state.pool.connection() as conn:
            count = await increment(conn, action + key)
        if count > limit:
            raise HTTPException(
                429, "Too many attempts. Please try again in ten minutes."
            )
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


async def issue(conn, request, response, user):
    token = secrets.token_urlsafe(32)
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
        "demo": settings.USE_MOCK_DATA,
        "keyless": settings.keyless,
        "reasoning": (
            "Keyless"
            if settings.keyless
            else {"groq": "Groq", "openai": "OpenAI"}.get(settings.LLM_PROVIDER, "AI")
        ),
    }


@router.post("/register", status_code=201)
async def register(body: Registration, request: Request, response: Response):
    await throttle(request, body.email, "register")
    async with request.app.state.hash_slots:
        encoded = await asyncio.to_thread(hasher.hash, body.password.get_secret_value())
    async with request.app.state.pool.connection() as conn:
        cursor = await conn.execute(
            """INSERT INTO ta_users(id,name,email,password_hash) VALUES (%s,%s,%s,%s)
            ON CONFLICT(email) DO NOTHING RETURNING id,name,email""",
            (uuid4(), body.name, body.email, encoded),
        )
        user = await cursor.fetchone()
        if not user:
            raise HTTPException(409, "Could not create an account with these details.")
        return await issue(conn, request, response, user)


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
    # Verification runs outside the transaction. A concurrent password change
    # must either revoke this session or make the verified hash stale.
    async with request.app.state.pool.connection() as conn:
        cursor = await conn.execute(
            "SELECT id,name,email FROM ta_users WHERE id=%s AND password_hash=%s FOR UPDATE",
            (user["id"], encoded),
        )
        verified = await cursor.fetchone()
        if not verified:
            raise HTTPException(401, "Incorrect email or password.")
        return await issue(conn, request, response, verified)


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


@router.patch("/account/password")
async def change_password(
    body: PasswordChange,
    request: Request,
    response: Response,
    user=Depends(require_user),
):
    await throttle(request, user["email"], "change-password")
    row = await query(
        request.app, "SELECT password_hash FROM ta_users WHERE id=%s", (user["id"],)
    )
    old = row["password_hash"]
    async with request.app.state.hash_slots:
        try:
            await asyncio.to_thread(
                hasher.verify, old, body.current_password.get_secret_value()
            )
        except VerificationError:
            raise HTTPException(400, "Incorrect current password.") from None
        encoded = await asyncio.to_thread(
            hasher.hash, body.new_password.get_secret_value()
        )
    async with request.app.state.pool.connection() as conn:
        result = await conn.execute(
            "UPDATE ta_users SET password_hash=%s WHERE id=%s AND password_hash=%s",
            (encoded, user["id"], old),
        )
        if not result.rowcount:
            raise HTTPException(409, "Password changed. Please sign in again.")
        # Abort the entire transaction if the initiating session was revoked.
        rows = await conn.execute(
            "DELETE FROM ta_sessions WHERE user_id=%s RETURNING digest, expires_at > clock_timestamp() AS active",
            (user["id"],),
        )
        current_digest = digest(request.cookies[COOKIE])
        if not any(
            r["digest"] == current_digest and r["active"] for r in await rows.fetchall()
        ):
            raise HTTPException(401, "Sign in to continue.")
        return await issue(conn, request, response, user)
