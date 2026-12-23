from langgraph.graph import END, START, StateGraph

from common.observability import agent

from .nodes.agents import domain, final_response, itinerary
from .nodes.final import clarify, refuse
from .nodes.guardrail import guardrail
from .nodes.supervisor import supervisor
from .state import TripState

PARALLEL = ("flight", "hotel", "weather")
STAGES = ["budget", "itinerary", "final_response"]


def collect(s):
    # Only one clarification may own the next turn. Resolve airport questions first.
    if (
        not s.get("needs_clarification")
        and "weather" in s["selected_agents"]
        and s.get("weather", {}).get("needs_region")
    ):
        return dict(
            needs_clarification=True,
            clarification_field="destination",
            clarification_context=s["user_query"],
            clarification_question="Several locations match. Which town, region and country should I use?",
        )
    return {}


def after_collect(s):
    if s.get("needs_clarification"):
        return "clarify"
    return next((a for a in STAGES if a in s["selected_agents"]), "final_response")


def after_supervisor(s):
    if s.get("needs_clarification"):
        return "clarify"
    return [a for a in PARALLEL if a in s["selected_agents"]] or after_collect(s)


def after_budget(s):
    return "itinerary" if "itinerary" in s["selected_agents"] else "final_response"


def build_graph(tools, checkpointer=None):
    g = StateGraph(TripState)
    for fn in (guardrail, supervisor, refuse, clarify, itinerary, final_response):
        g.add_node(agent(fn))
    g.add_edge(START, "guardrail")
    g.add_conditional_edges(
        "guardrail",
        lambda s: "supervisor" if s["guardrail"]["allowed"] else "refuse",
        ["supervisor", "refuse"],
    )
    g.add_conditional_edges(
        "supervisor", after_supervisor, ["clarify", *PARALLEL, *STAGES]
    )
    g.add_node("collect", collect)
    for name in PARALLEL:
        g.add_node(name, agent(domain(name, tools), name))
        g.add_edge(name, "collect")
    g.add_node("budget", agent(domain("budget", tools), "budget"))
    g.add_conditional_edges("collect", after_collect, [*STAGES, "clarify"])
    g.add_conditional_edges("budget", after_budget, STAGES[1:])
    if checkpointer:
        from .nodes.review import human_review

        g.add_node(agent(human_review))
        g.add_edge("itinerary", "human_review")
    else:
        g.add_edge("itinerary", "final_response")
    for name in ("refuse", "clarify", "final_response"):
        g.add_edge(name, END)
    return g.compile(checkpointer=checkpointer)
