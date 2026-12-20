from uuid import uuid4

from fastapi.testclient import TestClient
from test_graph_flow import GOA

from app.main import app


def test_api():
    with TestClient(app) as client:
        assert client.get("/health").json() == {"status": "ok"}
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
