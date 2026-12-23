import logging
import sys
from functools import wraps

from mcp.server.fastmcp import FastMCP

from common.config import settings
from common import providers
from common.provider_quota import outbound
from common.providers import ProviderLimit
from common.providers.costs import get_local_costs
from common.providers.flights import search_flights
from common.providers.geo import geocode_destination
from common.providers.hotels import search_hotels
from common.providers.weather import get_weather

providers.meter = outbound
logging.basicConfig(stream=sys.stderr, level=logging.WARNING)
mcp = FastMCP(
    "thinkaway-tools",
    port=8001,
    stateless_http=True,
    json_response=True,
    log_level="WARNING",
)


def expose(fn):
    @wraps(fn)
    async def safe(*args, **kwargs):
        try:
            return await fn(*args, **kwargs)
        except ProviderLimit as exc:
            return {"error": "provider_limit", "reason": exc.reason}
        except Exception:
            return {"error": fn.__name__ + " unavailable"}

    mcp.tool(structured_output=False)(safe)


for fn in (
    search_flights,
    search_hotels,
    get_weather,
    get_local_costs,
    geocode_destination,
):
    expose(fn)

if __name__ == "__main__":
    mcp.run(transport=settings.MCP_TRANSPORT)
