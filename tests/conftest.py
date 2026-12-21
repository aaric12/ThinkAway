"""Prevent the mock suite from invoking paid services through a developer's .env."""

import os

from psycopg.conninfo import conninfo_to_dict

# Never implicitly load a production URL or real credentials from a developer's .env.
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
url = os.environ.get("DATABASE_URL") or os.environ.get("TEST_DATABASE_URL", "")
try:
    db = conninfo_to_dict(url)
except Exception:
    raise RuntimeError("Invalid test database configuration") from None
host = db.get("host", "")
if (
    os.getenv("THINKAWAY_DB", "default") != "default"
    or not (host in ("localhost", "127.0.0.1", "::1") or host.startswith("/"))
    or not db.get("dbname")
    or "test" not in db["dbname"].lower()
    or "hostaddr" in db
    or "service" in db
):
    raise RuntimeError("Set DATABASE_URL to a local database with test in its name")
os.environ["DATABASE_URL"] = url

os.environ.update(
    USE_MOCK_DATA="true",
    SERPAPI_KEY="",
    OPENAI_API_KEY="",
    GROQ_API_KEY="",
    MODEL_NAME="",
    LLM_PROVIDER="openai",
    LANGSMITH_TRACING="false",
    LANGSMITH_API_KEY="",
    MCP_TRANSPORT="stdio",
    MAX_REVISIONS="3",
    COOKIE_SECURE="false",
)
