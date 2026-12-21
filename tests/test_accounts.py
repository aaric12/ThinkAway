import secrets

from accounts_helper import register
from fastapi.testclient import TestClient

from app.accounts import COOKIE
from app.main import app


def test_auth():
    with TestClient(app) as c:
        assert c.get("/api/session").json()["user"] is None
        assert c.post("/api/register", json={}).status_code == 403
        fields = register(c)
        original = c.cookies[COOKIE]
        assert (
            c.post(
                "/api/register", json={**fields, "email": fields["email"].upper()}
            ).status_code
            == 409
        )
        assert (
            c.post("/api/register", json={**fields, "password": "short"}).status_code
            == 422
        )
        assert (
            c.patch("/api/account", json={"name": "Ari"}).json()["user"]["name"]
            == "Ari"
        )
        assert (
            c.post("/api/logout", headers={"Sec-Fetch-Site": "cross-site"}).status_code
            == 403
        )
        assert c.post("/api/logout").status_code == 200
        assert (
            c.get("/api/session", headers={"cookie": COOKIE + "=" + original}).json()[
                "user"
            ]
            is None
        )
        assert (
            c.post(
                "/api/login", json={**fields, "password": secrets.token_urlsafe()}
            ).status_code
            == 401
        )
        res = c.post("/api/login", json=fields)
        assert res.json()["user"]["name"] == "Ari"
        assert (
            "HttpOnly" in res.headers["set-cookie"]
            and "SameSite=lax" in res.headers["set-cookie"]
        )
        assert "password" not in res.text and c.cookies[COOKIE] != original
        persisted = c.cookies[COOKIE]
    with TestClient(app) as c:
        c.cookies.set(COOKIE, persisted)
        assert c.get("/api/session").json()["user"]["email"] == fields["email"]


def test_throttle():
    with TestClient(app) as c:
        fields = register(c)
        for _ in range(8):
            assert (
                c.post(
                    "/api/login", json={**fields, "password": secrets.token_urlsafe()}
                ).status_code
                == 401
            )
        assert c.post("/api/login", json=fields).status_code == 429


def test_trip_isolation():
    from test_graph_flow import GOA

    with TestClient(app) as c:
        c.headers["X-ThinkAway"] = "1"
        assert c.post("/api/plan", json={"query": GOA}).status_code == 401
        assert c.get("/api/trips").status_code == 401
        owner = register(c)
        draft = c.post("/api/plan", json={"query": GOA}).json()
        tid = draft["thread_id"]
        assert (
            draft["flights"]["options"]
            and draft["hotels"]["options"]
            and draft["weather"]["daily"]
        )
        assert (
            draft["steps"]["itinerary"] == "Complete" and "final" not in draft["steps"]
        )
        assert c.get("/api/trips").json()["items"][0]["thread_id"] == tid
        clarification = c.post("/api/plan", json={"query": "Plan a trip"}).json()
        register(c)
        assert c.get("/api/trips").json()["items"] == []
        assert c.get("/api/state/" + tid).status_code == 404
        assert (
            c.post(
                "/api/resume", json={"thread_id": tid, "action": "approve"}
            ).status_code
            == 404
        )
        assert (
            c.post(
                "/api/plan",
                json={"thread_id": clarification["thread_id"], "query": GOA},
            ).status_code
            == 404
        )
        assert c.delete("/api/trips/" + tid).status_code == 404
        assert c.post("/api/login", json=owner).status_code == 200
        assert c.get("/api/state/" + tid).json() == draft
        assert c.delete("/api/trips/" + tid).status_code == 200
        assert c.get("/api/state/" + tid).status_code == 404
        assert (
            c.post(
                "/api/resume", json={"thread_id": tid, "action": "approve"}
            ).status_code
            == 404
        )


def test_session_expiry_and_password_storage():
    import psycopg

    from app.accounts import digest
    from common.config import settings

    with TestClient(app) as c:
        fields = register(c)
        assert (
            c.post(
                "/api/logout", headers={"Origin": "https://elsewhere.example"}
            ).status_code
            == 403
        )
        with psycopg.connect(settings.DATABASE_URL) as conn:
            stored = conn.execute(
                "SELECT password_hash FROM ta_users WHERE email=%s", (fields["email"],)
            ).fetchone()[0]
            assert stored.startswith("$argon2id$") and stored != fields["password"]
            expired = conn.execute(
                "UPDATE ta_sessions SET expires_at=now()-interval '1 second' WHERE digest=%s",
                (digest(c.cookies[COOKIE]),),
            )
            assert expired.rowcount == 1
        assert c.get("/api/session").json()["user"] is None
        assert c.get("/api/trips").status_code == 401


def test_password_boundaries():
    from uuid import uuid4

    with TestClient(app, headers={"X-ThinkAway": "1"}) as c:
        for size in (5, 6, 12, 13):
            value = secrets.token_hex(8)[:size]
            fields = dict(name="Test", email=f"{uuid4()}@example.org", password=value)
            result = c.post("/api/register", json=fields)
            valid = size in (6, 12)
            assert result.status_code == (201 if valid else 422)
            if valid:
                c.post("/api/logout")
                assert c.post("/api/login", json=fields).status_code == 200
            else:
                assert "6–12" in result.json()["detail"]
            owner = register(c)
            result = c.patch(
                "/api/account/password",
                json={"current_password": owner["password"], "new_password": value},
            )
            assert result.status_code == (200 if valid else 422)
            c.post("/api/logout")
            if valid:
                assert c.post("/api/login", json=owner).status_code == 401
                owner["password"] = value
            assert c.post("/api/login", json=owner).status_code == 200


def test_legacy_password_login_and_change():
    import psycopg
    from app.accounts import hasher
    from common.config import settings

    with TestClient(app) as c:
        fields = register(c)
        other = c.cookies[COOKIE]
        c.cookies.clear()
        fields["password"] = secrets.token_hex(64)
        with psycopg.connect(settings.DATABASE_URL) as conn:
            conn.execute(
                "UPDATE ta_users SET password_hash=%s WHERE email=%s",
                (hasher.hash(fields["password"]), fields["email"]),
            )
        url = "/api/account/password"
        body = dict(
            current_password=fields["password"], new_password=secrets.token_hex(5)
        )
        assert c.patch(url, json=body).status_code == 401
        assert c.post("/api/login", json=fields).status_code == 200
        assert (
            c.patch(
                url, json={**body, "current_password": secrets.token_hex(5)}
            ).status_code
            == 400
        )
        assert c.patch(url, json=body).status_code == 200
        assert c.get("/api/session").json()["user"]
        assert (
            c.get("/api/session", headers={"cookie": COOKIE + "=" + other}).json()[
                "user"
            ]
            is None
        )
