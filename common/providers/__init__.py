import asyncio
import logging
from collections import OrderedDict, deque
from datetime import datetime, timezone
from time import monotonic

import httpx
from tenacity import retry, retry_if_exception, stop_after_attempt, wait_exponential

from common.config import settings
from common.quota import Limit, ProviderCooldown

# Installed by the MCP entry point, after cache lookup and for each retry.
meter = None

logging.getLogger("httpx").setLevel(logging.WARNING)


class ProviderLimit(Exception):
    reason = "internal"


class ExternalLimit(ProviderLimit):
    reason = "external"


# The MCP process owns the cache. Striped locks bound memory and merge concurrent misses.
_cache = OrderedDict()
_locks = [asyncio.Lock() for _ in range(64)]
_windows = {"serp": deque(), "weather": deque()}
_cooldown = {}


def reserve(provider):
    now = monotonic()
    window = _windows[provider]
    while window and window[0] <= now - 60:
        window.popleft()
    limit = (
        settings.SERPAPI_PER_MINUTE
        if provider == "serp"
        else settings.OPEN_METEO_PER_MINUTE
    )
    if now < _cooldown.get(provider, 0):
        raise ExternalLimit()
    if len(window) >= limit:
        raise ProviderLimit()
    window.append(now)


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
async def _request(url, provider, params):
    if provider and not meter:
        reserve(provider)
    async with httpx.AsyncClient(timeout=settings.TOOL_TIMEOUT_SECONDS) as client:
        if provider and meter:
            try:
                await meter(provider)
            except ProviderCooldown:
                raise ExternalLimit() from None
            except Limit:
                raise ProviderLimit() from None
        response = await client.get(url, params=params)
        if provider and response.status_code == 429:
            retry_after = response.headers.get("retry-after", "")
            seconds = (
                max(1, min(86400, int(retry_after)))
                if retry_after.isdecimal() and len(retry_after) <= 8
                else 60
            )
            _cooldown[provider] = monotonic() + seconds
            if meter:
                await meter(provider, seconds)
            raise ExternalLimit()
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, dict) or data.get("error"):
            raise ValueError("Provider returned invalid data")
        return data


async def fetch(url, **params):
    provider = (
        "serp"
        if url == "https://serpapi.com/search.json"
        else "weather" if ".open-meteo.com/" in url else None
    )
    if not provider:
        return await _request(url, None, params)
    key = (url, tuple(sorted((k, str(v)) for k, v in params.items() if k != "api_key")))
    async with _locks[hash(key) % len(_locks)]:
        expiry, cached = _cache.get(key, (0, None))
        if expiry > monotonic():
            return cached
        try:
            data = await _request(url, provider, params)
        except httpx.HTTPError:
            raise ValueError("Travel provider unavailable") from None
        if provider == "serp":
            data["_retrieved_at"] = datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            )
        ttl = (
            3600
            if "geocoding" in url
            or params.get("engine") == "google_flights_autocomplete"
            else settings.SEARCH_CACHE_SECONDS
        )
        _cache[key] = (monotonic() + ttl, data)
        if len(_cache) > 128:
            _cache.popitem(last=False)
        return data


async def serp(engine, **params):
    if not settings.SERPAPI_KEY.strip():
        raise ValueError("SerpApi unavailable")
    if engine != "google_flights_autocomplete":
        params["currency"] = "INR"
    data = await fetch(
        "https://serpapi.com/search.json",
        engine=engine,
        api_key=settings.SERPAPI_KEY,
        hl="en",
        gl="in",
        **params
    )
    actual = data.get("search_parameters", {})
    if any(
        str(actual[k]).upper() != str(v).upper()
        for k, v in params.items()
        if k in actual
        and k
        in {
            "currency",
            "adults",
            "type",
            "departure_id",
            "arrival_id",
            "outbound_date",
            "return_date",
            "check_in_date",
            "check_out_date",
        }
    ):
        raise ValueError("Unexpected search parameters")
    return data


def price(value):
    return type(value) in (int, float) and 0 < value < 1e9


def retrieved(data):
    return data.get("search_metadata", {}).get("processed_at") or data.get(
        "_retrieved_at"
    )
