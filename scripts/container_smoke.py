"""Run inside the isolated CI image against the loopback HTTP listener only."""

import os
import re
import secrets
from uuid import uuid4

import httpx


def smoke():
    expected = {
        "LLM_PROVIDER": "demo",
        "USE_MOCK_DATA": "true",
        "LANGSMITH_TRACING": "false",
        "THINKAWAY_DB": "default",
        "PYTHON_DOTENV_DISABLED": "1",
    }
    if not __debug__ or any(os.getenv(k) != v for k, v in expected.items()):
        raise RuntimeError("Require isolated CI settings and enabled assertions")

    with httpx.Client(
        base_url="http://127.0.0.1:8090",
        headers={"X-ThinkAway": "1"},
        timeout=45,
        trust_env=False,
    ) as api:
        assert api.get("/health").raise_for_status().json() == {"status": "ok"}
        html = api.get("/dashboard").raise_for_status().text
        assert "ThinkAway" in html and '<div id="root">' in html
        for suffix, mime in (("js", "javascript"), ("css", "text/css")):
            asset = re.search(rf'"(/assets/[^"]+\.{suffix})"', html)
            assert asset, f"Missing compiled {suffix}"
            response = api.get(asset[1]).raise_for_status()
            assert mime in response.headers["content-type"] and response.content

        session = api.get("/api/session").raise_for_status().json()
        assert session["demo"] and session["keyless"] and session["user"] is None
        credentials = {
            "email": f"{uuid4()}@example.org",
            "password": secrets.token_urlsafe(9),
        }
        registration = api.post("/api/register", json={"name": "Demo", **credentials})
        assert registration.status_code == 201
        assert api.get("/api/session").json()["user"]
        api.post("/api/logout", json={}).raise_for_status()
        assert api.get("/api/session").json()["user"] is None
        assert api.get("/api/trips").status_code == 401
        api.post("/api/login", json=credentials).raise_for_status()
        query = "Plan a 4 day trip to Goa from Delhi in March, budget 40000, 2 people, beaches and food"
        plan = api.post("/api/plan", json={"query": query}).raise_for_status()
        draft = plan.json()
        assert draft["demo"] and draft["status"] == "awaiting_approval"
        for key in ("flight", "hotel", "weather", "budget", "itinerary"):
            assert draft["steps"][key] == "Complete", key
        assert draft["budget"] and draft["itinerary"]
        thread = draft["thread_id"]
        assert api.get(f"/api/state/{thread}").raise_for_status().json() == draft
        approved = api.post(
            "/api/resume",
            headers={"If-Match": plan.headers["etag"]},
            json={"thread_id": thread, "action": "approve"},
        ).raise_for_status()
        assert approved.json()["status"] == "completed"
        print("Health, assets, sessions, mock planning, restore and approval passed")


if __name__ == "__main__":
    smoke()
