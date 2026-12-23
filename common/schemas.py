from typing import Literal, Optional

from pydantic import BaseModel, Field


class TripConstraints(BaseModel):
    starting_city: Optional[str] = None
    origin: Optional[str] = None
    arrival_airport: Optional[str] = None
    destination: Optional[str] = None
    start_date: Optional[str] = None  # ISO yyyy-mm-dd
    end_date: Optional[str] = None
    num_days: Optional[int] = None
    travelers: int = 1
    budget_inr: Optional[float] = None
    style: Optional[Literal["budget", "mid", "luxury"]] = None
    interests: list[str] = Field(default_factory=list)
    notes: Optional[str] = None
    assumptions: list[str] = Field(default_factory=list)  # e.g. "start date assumed"


class GuardrailDecision(BaseModel):
    allowed: bool
    category: Literal["safe", "harmful", "off_topic", "prompt_injection"]
    reason: str


AgentName = Literal["flight", "hotel", "weather", "budget", "itinerary"]


class SupervisorPlan(BaseModel):
    constraints: TripConstraints
    selected_agents: list[AgentName]
    reasoning: str
    needs_clarification: bool = False
    clarification_question: Optional[str] = None


class FlightOption(BaseModel):
    airline: str
    flight_no: str
    depart_time: str
    arrive_time: str
    duration: str
    stops: int
    price_per_person_inr: float
    party_price_inr: Optional[float] = None
    route: str = ""


class FlightResult(BaseModel):
    searched_route: str = ""
    options: list[FlightOption]
    recommended_index: int = 0
    total_price_inr: float  # all travelers, round trip if return date given
    notes: str = ""
    retrieved_at: Optional[str] = None


class HotelOption(BaseModel):
    name: str
    area: str
    rating: float
    price_per_night_inr: float
    stay_price_inr: Optional[float] = None
    rate_note: str = ""


class HotelResult(BaseModel):
    options: list[HotelOption]
    recommended_index: int = 0
    nights: int
    total_price_inr: float
    notes: str = ""
    retrieved_at: Optional[str] = None


class WeatherDay(BaseModel):
    date: str
    temp_min_c: float
    temp_max_c: float
    rain_chance_pct: Optional[float] = None
    condition: str
    basis: str = ""


class WeatherResult(BaseModel):
    source: Literal["forecast", "climatology", "mixed", "historical"]
    daily: list[WeatherDay]
    summary: str
    packing_tips: list[str]


class BudgetResult(BaseModel):

    breakdown: dict[
        str, float
    ]  # flights, hotel, food, local_transport, activities, buffer
    total_inr: float
    budget_inr: Optional[float]
    partial: bool = False
    missing_costs: list[str] = Field(default_factory=list)
    per_person_inr: Optional[float] = None
    within_budget: Optional[bool]
    difference_inr: Optional[float]  # positive = under budget
    suggestions: list[str] = []
