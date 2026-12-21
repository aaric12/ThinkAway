import asyncio
import os
import sys
from pathlib import Path
from typing import Literal

import certifi
from dotenv import dotenv_values, load_dotenv
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from pydantic import BaseModel, ConfigDict, Field, field_validator


def database_override(target, path, environ=None):
    if target == "default":
        return {}
    if target not in ("neon", "neon-pooled"):
        raise RuntimeError("Invalid THINKAWAY_DB selection")
    try:
        keys = ("NEON_DIRECT_URL", "NEON_POOLED_URL")
        # Never mix a partial deployment secret with a developer's file.
        values = environ if environ is not None else {}
        if not any(key in values for key in keys):
            values = dotenv_values(path, interpolate=False)
        direct, pooled = [conninfo_to_dict(values[key]) for key in keys]
        host = direct["host"]
        endpoint, domain = host.split(".", 1)
        if (
            not host.endswith(".neon.tech")
            or not endpoint.startswith("ep-")
            or endpoint.endswith("-pooler")
            or pooled["host"] != f"{endpoint}-pooler.{domain}"
            or any(
                not direct[k] or direct[k] != pooled[k]
                for k in ("dbname", "user", "password")
            )
            or any(
                set(d)
                - {
                    "host",
                    "user",
                    "password",
                    "dbname",
                    "port",
                    "sslmode",
                    "channel_binding",
                }
                for d in (direct, pooled)
            )
        ):
            raise ValueError
        selected = pooled if target == "neon-pooled" else direct
        return {
            "DATABASE_URL": make_conninfo(
                "",
                **{
                    **selected,
                    "sslmode": "verify-full",
                    "sslrootcert": certifi.where(),
                    "connect_timeout": 10,
                },
            ),
            "hosted": True,
        }
    except Exception:
        raise RuntimeError(
            "Check the matching Neon URLs in the environment or .env.neon"
        ) from None


target = os.environ.get("THINKAWAY_DB", "default")
ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)
    LLM_PROVIDER: str = Field("openai", repr=False)
    MODEL_NAME: str = Field("", repr=False, validate_default=True)
    GROQ_API_KEY: str = Field("", repr=False)

    OPENAI_API_KEY: str = Field("", repr=False)
    USE_MOCK_DATA: bool = Field(True, repr=False)
    AMADEUS_CLIENT_ID: str = Field("", repr=False)
    AMADEUS_CLIENT_SECRET: str = Field("", repr=False)
    SEARCH_CACHE_SECONDS: int = Field(300, ge=1, repr=False)
    SERPAPI_PER_MINUTE: int = Field(12, ge=1, repr=False)
    OPEN_METEO_PER_MINUTE: int = Field(60, ge=1, repr=False)
    LIVE_PLANS_PER_10_MIN: int = Field(6, ge=1, repr=False)
    PLANS_PER_10_MIN: int = Field(20, ge=0, repr=False)
    PLANS_PER_DAY: int = Field(50, ge=0, repr=False)
    MAX_CONCURRENT_WORKFLOWS: int = Field(4, ge=0, repr=False)
    MAX_WORKFLOW_TOKENS: int = Field(64000, ge=0, repr=False)
    REGISTER_IP_PER_10_MIN: int = Field(60, ge=0, repr=False)
    REGISTER_EMAIL_PER_10_MIN: int = Field(8, ge=0, repr=False)
    LOGIN_IP_PER_10_MIN: int = Field(60, ge=0, repr=False)
    LOGIN_EMAIL_PER_10_MIN: int = Field(8, ge=0, repr=False)
    SERPAPI_PER_DAY: int = Field(20, ge=0, repr=False)
    SERPAPI_PER_MONTH: int = Field(100, ge=0, repr=False)
    OPEN_METEO_PER_DAY: int = Field(500, ge=0, repr=False)
    OPEN_METEO_PER_MONTH: int = Field(5000, ge=0, repr=False)
    GROQ_PER_DAY: int = Field(250, ge=0, repr=False)
    GROQ_PER_MONTH: int = Field(3000, ge=0, repr=False)
    OPENAI_PER_DAY: int = Field(250, ge=0, repr=False)
    OPENAI_PER_MONTH: int = Field(3000, ge=0, repr=False)
    SERPAPI_KEY: str = Field("", repr=False)
    MCP_TRANSPORT: Literal["stdio", "streamable-http"] = Field("stdio", repr=False)
    MCP_SERVER_URL: str = Field("http://localhost:8001/mcp", repr=False)
    hosted: bool = False
    LOW_MEMORY_MODE: bool = False
    DATABASE_URL: str = Field("postgresql://localhost:5432/tripmate", repr=False)
    LANGSMITH_TRACING: bool = Field(False, repr=False)
    LANGSMITH_API_KEY: str = Field("", repr=False)
    LANGSMITH_PROJECT: str = Field("ThinkAway", repr=False)
    COOKIE_SECURE: bool = Field(bool(os.getenv("RENDER")), repr=False)
    PORT: int = Field(8000, repr=False)
    DEFAULT_CURRENCY: Literal["INR"] = Field("INR", repr=False)
    MAX_REVISIONS: int = Field(3, ge=0, repr=False)
    TOOL_TIMEOUT_SECONDS: int = Field(25, gt=0, repr=False)

    @field_validator("COOKIE_SECURE")
    @classmethod
    def require_https_on_render(cls, value):
        if os.getenv("RENDER") and not value:
            raise ValueError("Render requires secure cookies")
        return value

    @field_validator("MODEL_NAME")
    @classmethod
    def provider_model(cls, value, info):
        default = (
            "openai/gpt-oss-20b"
            if info.data.get("LLM_PROVIDER") == "groq"
            else "gpt-4o-mini"
        )
        return value.strip() or default

    @property
    def keyless(self):
        return self.LLM_PROVIDER == "demo" or (
            self.LLM_PROVIDER == "openai" and not self.OPENAI_API_KEY.strip()
        )


settings = Settings(
    **(
        {
            k: os.environ[k]
            for k in Settings.model_fields
            if k in os.environ and k != "hosted"
        }
        | database_override(target, ROOT / ".env.neon", os.environ)
    )
)
os.environ.update(LANGSMITH_HIDE_INPUTS="true", LANGSMITH_HIDE_OUTPUTS="true")
os.environ.setdefault("LANGSMITH_PROJECT", settings.LANGSMITH_PROJECT)
# Only the explicit, content-free exporter may publish runs.
os.environ.update(
    LANGSMITH_TRACING="false", LANGCHAIN_TRACING_V2="false", LANGCHAIN_TRACING="false"
)
