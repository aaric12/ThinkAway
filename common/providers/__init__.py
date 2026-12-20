import logging

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from common.config import settings

logging.getLogger("httpx").setLevel(logging.WARNING)


def transient(e):
    return isinstance(e, httpx.TransportError) or (
        isinstance(e, httpx.HTTPStatusError)
        and (e.response.status_code == 429 or e.response.status_code >= 500)
    )


@retry(
    retry=retry_if_exception(transient),
    stop=stop_after_attempt(3),
    wait=wait_exponential(multiplier=0.25),
    reraise=True,
)
async def fetch(url, **params):
    async with httpx.AsyncClient(timeout=settings.TOOL_TIMEOUT_SECONDS) as client:
        response = await client.get(url, params=params)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("error"):
            raise ValueError("Provider returned invalid data")
        return data


async def serp(engine, **params):
    return await fetch(
        "https://serpapi.com/search.json",
        engine=engine,
        api_key=settings.SERPAPI_KEY,
        currency="INR",
        **params,
    )
