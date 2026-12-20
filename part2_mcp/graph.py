from langgraph.graph import StateGraph, START, END
from app.state import TripState
from .agents import domain,itinerary,final_response
from .extract import extract_trip


def build_graph(tools):
    g=StateGraph(TripState)
    g.add_node(extract_trip)
    g.add_edge(START,"extract_trip")
    g.add_node("collect",lambda s:{})
    for name in ("flight","hotel","weather"):
        g.add_node(name,domain(name,tools))
        g.add_edge("extract_trip",name)
        g.add_edge(name,"collect")
    g.add_node("budget",domain("budget",tools))
    g.add_node(itinerary)
    g.add_node(final_response)
    g.add_edge("collect","budget")
    g.add_edge("budget","itinerary")
    g.add_edge("itinerary","final_response")
    g.add_edge("final_response",END)
    return g.compile()
