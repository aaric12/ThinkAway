import json
import secrets
from uuid import uuid4

import httpx
import pytest
from langchain_groq import ChatGroq
from langchain_mcp_adapters.tools import load_mcp_tools
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command

from app.graph import build_graph
from app.mcp_client import build_client
from common import llm
from common.config import Settings
from common.schemas import GuardrailDecision


@pytest.fixture
def provider(monkeypatch):
    cfg = Settings(LLM_PROVIDER="groq", GROQ_API_KEY=secrets.token_urlsafe())
    monkeypatch.setattr(llm, "cfg", cfg)
    return cfg


def test_selection(provider, monkeypatch):
    assert isinstance(llm.get_llm(), ChatGroq)
    assert provider.MODEL_NAME == "openai/gpt-oss-20b"
    assert provider.GROQ_API_KEY not in repr(provider)
    for mock in (True, False):
        monkeypatch.setattr(llm, "cfg", Settings(USE_MOCK_DATA=mock))
        assert llm.get_llm() is None
        monkeypatch.setattr(
            llm, "cfg", Settings(LLM_PROVIDER="groq", USE_MOCK_DATA=mock)
        )
        with pytest.raises(llm.ModelError, match="GROQ_API_KEY"):
            llm.get_llm()
    monkeypatch.setattr(
        llm,
        "cfg",
        provider.model_copy(update={"MODEL_NAME": "custom", "USE_MOCK_DATA": False}),
    )
    assert llm.get_llm().model_name == "custom"
    monkeypatch.setattr(llm, "cfg", Settings(OPENAI_API_KEY=secrets.token_urlsafe()))
    monkeypatch.setattr(
        llm,
        "init_chat_model",
        lambda model, **kwargs: (model, kwargs["model_provider"]),
    )
    assert llm.get_llm() == ("gpt-4o-mini", "openai")


def completion(request, text, calls=None):
    message = {"role": "assistant", "content": text}
    if calls:
        message["tool_calls"] = calls
    return httpx.Response(
        200,
        request=request,
        json={
            "id": "chat-test",
            "model": "openai/gpt-oss-20b",
            "object": "chat.completion",
            "created": 1,
            "choices": [
                {
                    "index": 0,
                    "finish_reason": "tool_calls" if calls else "stop",
                    "message": message,
                }
            ],
        },
    )


@pytest.mark.asyncio
async def test_groq_graph(provider, monkeypatch):
    requests = []
    tools_called = []

    async def send(self, request, **kwargs):
        body = json.loads(request.content)
        requests.append(body)
        assert request.url.host == "api.groq.com"
        assert "tools" not in body or "response_format" not in body
        assert body["model"] == provider.MODEL_NAME
        assert body["max_tokens"] > 0
        prompt = body["messages"][0]["content"]
        if "response_format" in body:
            spec = body["response_format"]["json_schema"]
            if spec["name"] == "GuardrailDecision":
                return completion(
                    request,
                    json.dumps(dict(allowed=True, category="safe", reason="Travel")),
                )
            assert spec["name"] == "SupervisorPlan"
            return completion(
                request,
                json.dumps(
                    dict(
                        constraints=dict(
                            destination="Goa",
                            origin="Delhi",
                            budget_inr=500,
                            num_days=2,
                        ),
                        selected_agents=[
                            "flight",
                            "hotel",
                            "weather",
                            "budget",
                            "itinerary",
                        ],
                        reasoning="Trip",
                    )
                ),
            )
        if "tools" in body:
            name = body["tools"][0]["function"]["name"]
            tools_called.append(name)
            args = json.loads(body["messages"][1]["content"])["tool_arguments"]
            return completion(
                request,
                None,
                [
                    dict(
                        id="call1",
                        type="function",
                        function=dict(name=name, arguments=json.dumps(args)),
                    )
                ],
            )
        if "Breakdown" in prompt:
            return completion(
                request, "Skip paid activities for savings up to INR 2400."
            )
        if "expert travel" in prompt:
            return completion(
                request,
                "## Day 1 - "
                + ("beach" if "Previous draft" in prompt else "walk")
                + "\n## Day 2 - market",
            )
        return completion(request, "Carry water.")

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    async with build_client().session("tripmate") as session:
        graph = build_graph(await load_mcp_tools(session), InMemorySaver())
        config = {"configurable": {"thread_id": str(uuid4())}}
        s = await graph.ainvoke(
            {"user_query": "Plan 2 days in Goa from Delhi budget 500"}, config
        )
        assert s["guardrail"]["allowed"] and "walk" in s["itinerary"]
        assert s["budget"]["total_inr"] == sum(s["budget"]["breakdown"].values())
        assert "INR 2400" in s["budget"]["suggestions"][0]
        assert not s["errors"]
        assert s["budget"]["within_budget"] is False and s["flights"]["options"]
        s = await graph.ainvoke(
            Command(resume=dict(action="revise", feedback="more beach")), config
        )
        assert "beach" in s["itinerary"] and s["revision_count"] == 1
        s = await graph.ainvoke(Command(resume=dict(action="approve")), config)
        assert s["approved"] and "Carry water." in s["final_response"]
    assert sorted(tools_called) == ["get_weather", "search_flights", "search_hotels"]
    assert len(requests) == 9


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "failure,count", [(401, 1), (429, 2), (503, 2), ("timeout", 2), ("invalid", 2)]
)
async def test_fail_closed(provider, monkeypatch, failure, count):
    calls = []

    async def send(self, request, **kwargs):
        calls.append(request)
        if failure == "timeout":
            raise httpx.ReadTimeout("private", request=request)
        if failure == "invalid":
            return completion(request, '{"category":"safe"}')
        return httpx.Response(
            failure, request=request, json={"error": {"message": "private"}}
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(llm.ModelError) as exc:
        await llm.ask(
            "classify",
            "Plan a trip contact travel@example.org " + provider.GROQ_API_KEY,
            GuardrailDecision,
        )
    assert isinstance(exc.value, llm.ModelRateLimit) == (failure == 429)
    assert len(calls) == count and "private" not in str(exc.value)
    for call in calls:
        assert b"travel@example.org" not in call.content
        assert provider.GROQ_API_KEY.encode() not in call.content


@pytest.mark.asyncio
async def test_blocked_then_weather_only(provider, monkeypatch):
    from provider_tools import TOOLS

    responses = [
        dict(allowed=False, category="off_topic", reason="Unrelated"),
        dict(allowed=True, category="safe", reason="Weather"),
        dict(
            constraints={"destination": "Manali"},
            selected_agents=["weather"],
            reasoning="Forecast only",
        ),
    ]
    names = []

    async def send(self, request, **kwargs):
        body = json.loads(request.content)
        if "response_format" in body:
            names.append(body["response_format"]["json_schema"]["name"])
            return completion(request, json.dumps(responses.pop(0)))
        if "tools" in body:
            name = body["tools"][0]["function"]["name"]
            names.append(name)
            args = json.loads(body["messages"][1]["content"])["tool_arguments"]
            return completion(
                request,
                None,
                [
                    dict(
                        id="weather",
                        type="function",
                        function=dict(name=name, arguments=json.dumps(args)),
                    )
                ],
            )
        names.append("final")
        return completion(request, "Pack layers.")

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    graph = build_graph(TOOLS)
    blocked = await graph.ainvoke({"user_query": "Explain algebra"})
    assert blocked["status"] == "blocked" and names == ["GuardrailDecision"]
    s = await graph.ainvoke({"user_query": "Weather in Manali"})
    assert s["selected_agents"] == ["weather"] and s["weather"]["daily"]
    assert names == [
        "GuardrailDecision",
        "GuardrailDecision",
        "SupervisorPlan",
        "get_weather",
        "final",
    ]


def test_scope_and_redaction(provider):
    data = {
        "password": "private-password",
        "session_token": "private-token",
        "trip": [
            "Goa 2027-01-12",
            "user@example.org",
            "phone +91 9876543210",
            "password is a long secret",
        ],
    }
    filtered = llm.clean_data(data)
    assert filtered == {
        "trip": ["Goa 2027-01-12", "[private]", "phone [private]", "[private]"]
    }


@pytest.mark.asyncio
async def test_wrong_flight_tool_arguments_rejected(provider, monkeypatch):
    from provider_tools import TOOLS

    tool = next(t for t in TOOLS if t.name == "search_flights")
    args = dict(
        origin="Dehradun", destination="Mumbai", depart_date="2035-01-19", travelers=1
    )
    calls = []

    async def send(self, request, **kwargs):
        calls.append(request)
        return completion(
            request,
            None,
            [
                dict(
                    id="flight",
                    type="function",
                    function=dict(
                        name=tool.name,
                        arguments=json.dumps({**args, "origin": "Delhi"}),
                    ),
                )
            ],
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with pytest.raises(llm.ModelError):
        await llm.ask("Flight", {"tool_arguments": args}, tool=tool)
    assert len(calls) == 2
