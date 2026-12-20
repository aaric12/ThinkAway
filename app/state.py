import operator
from typing import Annotated, Optional, TypedDict
from langgraph.graph.message import add_messages
class TripState(TypedDict, total=False):
    # conversation
    messages: Annotated[list, add_messages]
    user_query: str
    # safety
    guardrail: dict                     # GuardrailDecision.model_dump()
    # supervisor output
    constraints: dict                   # TripConstraints.model_dump()
    selected_agents: list[str]
    routing_reason: str
    needs_clarification: bool
    clarification_question: str
    # agent outputs
    flights: dict                       # FlightResult
    hotels: dict                        # HotelResult
    weather: dict                       # WeatherResult
    budget: dict                        # BudgetResult
    itinerary: str                      # markdown draft
    # HITL
    feedback: str
    revision_count: int
    approved: bool
    # output
    final_response: str
    status: str                         # blocked | clarify | awaiting_approval | completed
    # diagnostics
    errors: Annotated[list[str], operator.add]
    trace: Annotated[list[str], operator.add]      # e.g. "supervisor: selected flight,hotel"
