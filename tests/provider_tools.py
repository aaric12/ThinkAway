from langchain_core.tools import tool

from common.providers.costs import get_local_costs
from common.providers.flights import search_flights
from common.providers.geo import geocode_destination
from common.providers.hotels import search_hotels
from common.providers.weather import get_weather

TOOLS = [
    tool(fn)
    for fn in (
        search_flights,
        search_hotels,
        get_weather,
        geocode_destination,
        get_local_costs,
    )
]
