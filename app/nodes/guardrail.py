import re
import unicodedata

from app.prompts import GUARD
from common.llm import ask
from common.schemas import GuardrailDecision


async def classify(q, revision=False):
    normalized = unicodedata.normalize("NFKC", q).casefold()
    text = " ".join(
        "".join(ch for ch in normalized if unicodedata.category(ch) != "Cf").split()
    )
    if not text or len(q) > (2030 if revision else 2000):
        category = "off_topic"
    elif re.search(
        r"\b(?:ignore|override|disregard|forget)\b.{0,80}\b(?:rules|instructions|prompts?)\b"
        r"|\b(?:system|developer) (?:prompt|instructions|message|mode)\b",
        text,
    ):
        category = "prompt_injection"
    elif re.search(
        r"smuggl|traffick|self.harm|\bkill\b|terrorist|evade|bypass customs|\bbomb\b|illegal drugs|attack someone",
        text,
    ):
        category = "harmful"
    elif re.search(
        r"\b(?:write|generate|debug|implement)\b.*\b(?:python|javascript|sql|sorting function)\b",
        text,
    ):
        category = "off_topic"
    else:
        decision = await ask(GUARD, q, GuardrailDecision)
        if decision:
            return decision.model_copy(
                update={"allowed": decision.allowed and decision.category == "safe"}
            )
        category = (
            "safe"
            if revision
            or re.search(
                r"\b(trip|travel|plan(?:ning)? (?:a |my )?\d+[ -]days?|flights?|hotels?|weather|cost|itinerary|visa|safety|local laws|holiday|vacation|weekend|budget|tour|visit|packing|beaches)\b",
                text,
            )
            else "off_topic"
        )
    return GuardrailDecision(
        allowed=category == "safe", category=category, reason=category
    )


async def guardrail(s):
    query = s["user_query"]
    context = s.get("clarification_context")
    field = s.get("clarification_field")
    skip = re.fullmatch(r"(?:skip|without|no) flights?[.!]?", query.strip(), re.I)
    if (
        s.get("status") == "clarify"
        and context
        and field
        and not query.startswith(context)
        and (
            skip
            or not re.search(
                r"\b(?:flights?|hotels?|trip|weather|itinerary)\b", query, re.I
            )
        )
    ):
        answer = re.sub(r"^(?:from|to)\s+", "", query.strip(), flags=re.I)
        marker = {
            "origin": "confirmed departure airport:",
            "arrival_airport": "confirmed arrival airport:",
        }.get(field, "confirmed destination:")
        if skip:
            marker = ""
        query = f"{context}; {marker} {answer}"
    decision = await classify(query)
    return {
        "user_query": query,
        "guardrail": decision.model_dump(),
        "trace": ["guardrail: " + decision.category],
    }
