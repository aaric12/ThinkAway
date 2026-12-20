from langchain_core.tools import tool
from common.providers.flights import search_flights
from common.providers.hotels import search_hotels
from common.providers.weather import get_weather
from common.providers.geo import geocode_destination
from common.providers.costs import get_local_costs

TOOLS = [tool(fn) for fn in (search_flights, search_hotels, get_weather,
                              geocode_destination, get_local_costs)]
