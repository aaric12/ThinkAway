"""Prevent the mock suite from invoking paid services through a developer's .env."""

import os

os.environ.update(
    USE_MOCK_DATA="true",
    OPENAI_API_KEY="",
    LLM_PROVIDER="openai",
    LANGSMITH_TRACING="false",
    LANGSMITH_API_KEY="",
    MCP_TRANSPORT="stdio",
    MAX_REVISIONS="3",
    COOKIE_SECURE="false",
)
