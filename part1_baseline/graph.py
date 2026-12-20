from langgraph.graph import StateGraph, START, END
from app.state import TripState
from .tools import TOOLS
from .agents import domain,itinerary,final_response

g=StateGraph(TripState)
prev=START
for name in ("flight","hotel","weather","budget","itinerary","final_response"):
    g.add_node(name,{"itinerary":itinerary,"final_response":final_response}.get(name) or domain(name,TOOLS))
    g.add_edge(prev,name)
    prev=name
g.add_edge(prev,END)
graph=g.compile()
