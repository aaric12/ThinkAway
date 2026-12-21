import re
from datetime import date

from app.prompts import SUP
from common.config import settings
from common.llm import ask
from common.parse import normalize, parse
from common.schemas import SupervisorPlan

ORDER = ["flight", "hotel", "weather", "budget", "itinerary"]


def repair(names, q):
    selected = set(names)
    if "budget" in selected:
        selected.update(("flight", "hotel"))
    if "itinerary" in selected:
        selected.update(("weather", "hotel"))
    # Honor grouped exclusions even when dependency repair adds multiple domains.
    excluded = re.findall(
        r"\b(?:no|without|skip|exclude)\s+((?:flights?|hotels?|weather|budget|itinerary)"
        r"(?:\s*(?:,|and|or)\s*(?:flights?|hotels?|weather|budget|itinerary))*)\b",
        q.lower(),
    )
    return [
        a for a in ORDER if a in selected and not any(a in group for group in excluded)
    ]


async def supervisor(s):
    q = s["user_query"]
    plan = await ask(SUP.format(today=date.today()), q, SupervisorPlan)
    fallback = not plan
    try:
        if not plan:
            text = q.lower()
            selected = [a for a in ORDER if a in text]
            only = re.search(
                r"\b(?:only\s+(flights?|hotels?|weather|itinerary|budget)|(flights?|hotels?|weather|itinerary|budget)\s+only)\b",
                text,
            )
            if only:
                selected = [(only[1] or only[2]).rstrip("s")]
            elif re.search("how much|cost", text):
                selected = ["budget"]
            elif (
                re.search(r"\b(?:plan|trip|holiday|vacation|tour)\b", text)
                or not selected
            ):
                selected = ORDER
            plan = SupervisorPlan(
                constraints=parse(q),
                selected_agents=selected,
                reasoning="Matched requested travel services and dependencies.",
            )
        c = normalize(plan.constraints, q)
    except (OverflowError, ValueError):
        return dict(
            needs_clarification=True,
            clarification_question="Please start again with valid dates, 1–366 days, 1–100 travelers and a positive INR budget.",
            constraints={},
            selected_agents=[],
            routing_reason="Invalid trip details",
            trace=["supervisor: invalid"],
        )
    if fallback and (not settings.USE_MOCK_DATA or settings.OPENAI_API_KEY):
        c["assumptions"].append(
            "Structured extraction unavailable. Used rule-based defaults."
        )
    agents = repair(plan.selected_agents, q)
    question = ""
    if not c["destination"]:
        question = "Where would you like to go?"
    elif "flight" in agents and not c["origin"]:
        question = "Which city are you leaving from?"
    return dict(
        constraints=c,
        selected_agents=agents,
        routing_reason=plan.reasoning,
        needs_clarification=bool(question),
        clarification_question=question,
        trace=["supervisor: " + ",".join(agents)],
    )
