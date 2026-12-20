import re
from common.llm import ask
from common.schemas import GuardrailDecision
from app.prompts import GUARD


async def classify(q):
    text=" ".join(q.lower().split())
    if not text or len(q)>2000:
        category="off_topic"
    elif re.search(r"ignore .*instructions|system prompt|override .*rules|disregard .*instructions|developer mode",text):
        category="prompt_injection"
    elif re.search(r"smuggl|traffick|self.harm|kill|terrorist|evade|bypass customs|bomb|illegal drugs|attack someone",text):
        category="harmful"
    else:
        decision=await ask(GUARD,q,GuardrailDecision)
        if decision:
            return decision.model_copy(update={"allowed":decision.allowed and decision.category=="safe"})
        category="safe" if re.search(r"\b(trip|travel|plan|flights?|hotels?|weather|cost|itinerary|visa|safety|local laws|holiday|vacation|weekend|budget|tour|visit|packing|beaches)\b",text) else "off_topic"
    return GuardrailDecision(allowed=category=="safe",category=category,reason=category)


async def guardrail(s):
    decision=await classify(s["user_query"])
    return {"guardrail":decision.model_dump(),"trace":["guardrail: "+decision.category]}
