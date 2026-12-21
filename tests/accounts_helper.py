import secrets
from uuid import uuid4


def register(client):
    client.headers["X-ThinkAway"] = "1"
    fields = dict(
        name="Traveler",
        email=f"{uuid4()}@example.org",
        password=secrets.token_urlsafe(9),
    )
    result = client.post("/api/register", json=fields)
    assert result.status_code == 201
    return fields
