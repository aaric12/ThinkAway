from common.agents import final_response


async def refuse(s):
    message="I can only help with travel planning. Please send a travel-related request."
    if s["guardrail"]["category"]=="harmful":
        message="I can help you find safer ways to travel. Would you like help planning a safe trip?"
    return dict(status="blocked",final_response=message)


async def clarify(s):
    return dict(status="clarify",final_response=s["clarification_question"])
