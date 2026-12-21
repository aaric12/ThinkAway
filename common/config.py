import asyncio
import os
import sys
from typing import Literal

from dotenv import load_dotenv
from pydantic import BaseModel, ConfigDict, Field

load_dotenv()
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())


class Settings(BaseModel):
    model_config = ConfigDict(frozen=True, hide_input_in_errors=True)
    LLM_PROVIDER: str = Field("openai", repr=False)
    MODEL_NAME: str = Field("gpt-4o-mini", repr=False)
    OPENAI_API_KEY: str = Field("", repr=False)
    USE_MOCK_DATA: bool = Field(True, repr=False)
    AMADEUS_CLIENT_ID: str = Field("", repr=False)
    AMADEUS_CLIENT_SECRET: str = Field("", repr=False)
    SERPAPI_KEY: str = Field("", repr=False)
    MCP_TRANSPORT: Literal["stdio", "streamable-http"] = Field("stdio", repr=False)
    MCP_SERVER_URL: str = Field("http://localhost:8001/mcp", repr=False)
    DATABASE_URL: str = Field("postgresql://localhost:5432/tripmate", repr=False)
    LANGSMITH_TRACING: bool = Field(False, repr=False)
    LANGSMITH_API_KEY: str = Field("", repr=False)
    LANGSMITH_PROJECT: str = Field("thinkaway", repr=False)
    COOKIE_SECURE: bool = Field(bool(os.getenv("RENDER")), repr=False)
    PORT: int = Field(8000, repr=False)
    DEFAULT_CURRENCY: Literal["INR"] = Field("INR", repr=False)
    MAX_REVISIONS: int = Field(3, ge=0, repr=False)
    TOOL_TIMEOUT_SECONDS: int = Field(25, gt=0, repr=False)


settings = Settings(
    **{k: os.environ[k] for k in Settings.model_fields if k in os.environ}
)
os.environ.update(LANGSMITH_HIDE_INPUTS="true", LANGSMITH_HIDE_OUTPUTS="true")
os.environ.setdefault("LANGSMITH_PROJECT", settings.LANGSMITH_PROJECT)
if not settings.LANGSMITH_API_KEY:
    os.environ["LANGSMITH_TRACING"] = "false"
