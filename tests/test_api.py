from uuid import uuid4

from accounts_helper import register
from fastapi.testclient import TestClient
from test_graph_flow import GOA

from app.main import app


def test_api():
    with TestClient(app) as client:
        register(client)
        assert client.get("/health").json() == {"status": "ok"}
        info = client.get("/openapi.json").json()["info"]
        assert info["title"] == "ThinkAway"
        assert info["description"] == "Multi-Agent AI Travel Planning Platform"
        assert info["summary"] == "Think smart. Get away."
        for route in ("/docs", "/redoc"):
            assert "<title>ThinkAway" in client.get(route).text
        for data in [
            {"query": ""},
            {"query": "a" * 2001},
            {"query": "x", "thread_id": "bad"},
        ]:
            assert client.post("/api/plan", json=data).status_code == 422
        assert (
            client.post(
                "/api/resume", json={"thread_id": str(uuid4()), "action": "approve"}
            ).status_code
            == 404
        )
        draft = client.post("/api/plan", json={"query": GOA}).json()
        assert draft["status"] == "awaiting_approval"
        tid = draft["thread_id"]
        assert client.get("/api/state/" + tid).json() == draft
        data = dict(thread_id=tid, action="approve")
        assert client.post("/api/resume", json=data).json()["status"] == "completed"
        assert client.post("/api/resume", json=data).status_code == 404


def test_registration_model_throttle(monkeypatch):
    from common import llm

    async def limited(*args, **kwargs):
        raise llm.ModelRateLimit("Model rate limit reached. Please retry later.")

    with TestClient(app) as client:
        register(client)
        monkeypatch.setattr("app.nodes.guardrail.ask", limited)
        response = client.post("/api/plan", json={"query": GOA})
        assert response.status_code == 429
        assert "Model rate limit" in response.json()["detail"]
        assert client.get("/api/trips").json()["items"] == []
