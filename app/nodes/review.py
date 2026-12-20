from typing import Literal

from langgraph.types import Command, interrupt

from common.config import settings


async def human_review(state) -> Command[Literal["itinerary", "final_response"]]:
    # IMPORTANT: no side effects before interrupt(); this node re-runs from the top on resume.
    decision = interrupt(
        {
            "type": "approval_request",
            "draft": state["itinerary"],
            "budget": state.get("budget"),
            "revision_count": state.get("revision_count", 0),
        }
    )
    rev = state.get("revision_count", 0)
    if decision.get("action") == "approve":
        return Command(goto="final_response", update={"approved": True})
    if rev >= settings.MAX_REVISIONS:
        return Command(
            goto="final_response",
            update={
                "approved": False,
                "errors": ["Revision limit reached; finalising latest draft."],
            },
        )
    return Command(
        goto="itinerary",
        update={"feedback": decision.get("feedback", ""), "revision_count": rev + 1},
    )
