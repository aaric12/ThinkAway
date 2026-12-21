import secrets
from uuid import uuid4

import httpx
import pytest
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from provider_tools import TOOLS
from test_graph_flow import GOA

from app.graph import build_graph
from common import llm, observability as obs


@pytest.fixture
def exported(monkeypatch):
    rows = []

    async def capture(batch):
        rows.extend(batch)

    monkeypatch.setattr(obs, "_send", capture)
    monkeypatch.setattr(
        obs,
        "settings",
        obs.settings.model_copy(
            update={"LANGSMITH_TRACING": True, "LANGSMITH_API_KEY": secrets.token_hex()}
        ),
    )
    return rows


@pytest.mark.asyncio
async def test_private_graph_and_review(exported):
    graph = build_graph(TOOLS, InMemorySaver())
    tid = str(uuid4())
    cfg = {"configurable": {"thread_id": tid}}
    with obs.span("trip_plan", root=True):
        await graph.ainvoke({"user_query": GOA}, cfg)
    for action in ("revise", "approve"):
        with obs.span("trip_" + action, root=True):
            await graph.ainvoke(
                Command(resume={"action": action, "feedback": "private sunrise"}), cfg
            )
    await obs.flush()
    nodes = {r["name"]: r for r in exported}
    assert {
        "human_review",
        "trip_revise",
        "trip_approve",
        "final_response",
    } <= nodes.keys()
    assert nodes["mcp.search_flights"]["parent_run_id"] == nodes["flight"]["id"]
    assert sum(r["run_type"] == "tool" for r in exported) == 4
    assert "flight" in nodes["supervisor"]["extra"]["metadata"]["routes"]
    assert all(
        not r["inputs"] and not r["outputs"] and r["end_time"] >= r["start_time"]
        for r in exported
    )
    assert any(
        r["extra"]["metadata"].get("status") == "awaiting_approval" for r in exported
    )
    for private in (
        tid,
        "Delhi",
        "Goa",
        "private sunrise",
        obs.settings.LANGSMITH_API_KEY,
    ):
        assert private not in str(exported)


@pytest.mark.asyncio
async def test_real_retry_path(exported, monkeypatch):
    cfg = llm.cfg.model_copy(
        update={
            "LLM_PROVIDER": "groq",
            "MODEL_NAME": "openai/gpt-oss-20b",
            "GROQ_API_KEY": secrets.token_hex(),
        }
    )
    monkeypatch.setattr(llm, "cfg", cfg)
    calls = []

    async def send(self, request, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(
                503, request=request, json={"error": {"message": "private failure"}}
            )
        return httpx.Response(
            200,
            request=request,
            json={
                "model": cfg.MODEL_NAME,
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "private response"},
                        "index": 0,
                        "finish_reason": "stop",
                    }
                ],
                "usage": {
                    "prompt_tokens": 10,
                    "completion_tokens": 3,
                    "total_tokens": 13,
                },
            },
        )

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    with obs.span("trip_plan", root=True):
        assert (
            await llm.ask("private instructions", "private query") == "private response"
        )
    await obs.flush()
    _, first, second = exported
    assert first["error"] and second["extra"]["metadata"]["retry"]
    assert second["extra"]["usage_metadata"]["total_tokens"] == 13
    assert "private" not in str(exported) and cfg.GROQ_API_KEY not in str(exported)


@pytest.mark.asyncio
async def test_disabled_and_export_failure(monkeypatch):
    calls = []

    def offline():
        calls.append(1)
        raise ConnectionError("private")

    monkeypatch.setattr(obs, "_client", offline)
    with obs.span("trip_plan", root=True):
        assert not obs._current.get()
    assert not calls
    monkeypatch.setattr(
        obs,
        "settings",
        obs.settings.model_copy(
            update={"LANGSMITH_TRACING": True, "LANGSMITH_API_KEY": secrets.token_hex()}
        ),
    )
    with obs.span("trip_plan", root=True):
        result = await build_graph(TOOLS).ainvoke({"user_query": GOA})
    await obs.flush()
    assert calls and result["itinerary"]


@pytest.mark.asyncio
async def test_sdk_wire_payload(monkeypatch):
    import json

    from langsmith import Client, schemas

    cfg = obs.settings.model_copy(
        update={
            "LANGSMITH_TRACING": True,
            "LANGSMITH_API_KEY": secrets.token_hex(),
            "LANGSMITH_PROJECT": "ThinkAway",
        }
    )
    monkeypatch.setattr(obs, "settings", cfg)
    sent = []

    def capture(self, body, **kwargs):
        sent.extend(json.loads(body)["post"])

    monkeypatch.setattr(Client, "_post_batch_ingest_runs", capture)
    monkeypatch.setattr(
        Client, "info", property(lambda self: schemas.LangSmithInfo(version="1.0"))
    )
    monkeypatch.setattr(obs, "_client", obs._client.__wrapped__)
    with obs.synthetic_runs() as ids:
        with obs.span("trip_plan", root=True):
            with pytest.raises(ValueError):
                with obs.span("guardrail"):
                    raise ValueError("private error")
    await obs.flush()
    assert len(sent) == 2
    assert {str(r["id"]): r["name"] for r in sent} == ids
    assert all(
        r["session_name"] == "ThinkAway"
        and not r.get("inputs")
        and not r.get("outputs")
        for r in sent
    )
    assert "private error" not in str(sent) and cfg.LANGSMITH_API_KEY not in str(sent)
