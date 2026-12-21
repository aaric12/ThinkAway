import os
import sys

from langchain_mcp_adapters.client import MultiServerMCPClient

from common.config import settings


def build_client():
    if settings.MCP_TRANSPORT == "stdio":
        cfg = dict(
            command=sys.executable,
            args=["-m", "mcp_server.server"],
            transport="stdio",
            env={
                "PYTHON_DOTENV_DISABLED": "1",
                **{
                    k: v
                    for k, v in os.environ.items()
                    if k
                    in (
                        "USE_MOCK_DATA",
                        "OPEN_METEO_PER_MINUTE",
                        "SERPAPI_PER_MINUTE",
                        "SEARCH_CACHE_SECONDS",
                        "SERPAPI_KEY",
                        "TOOL_TIMEOUT_SECONDS",
                        "PATH",
                    )
                },
            },
        )
    else:
        cfg = dict(url=settings.MCP_SERVER_URL, transport="streamable_http")
    return MultiServerMCPClient({"tripmate": cfg})
