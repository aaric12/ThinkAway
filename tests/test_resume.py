from uuid import uuid4

import pytest
from langgraph.types import Command
from test_graph_flow import GOA

from app.main import app, lifespan


@pytest.mark.asyncio
async def test_restart():
    config = {"configurable": {"thread_id": str(uuid4())}}
    async with lifespan(app):
        s = await app.state.graph.ainvoke({"user_query": GOA}, config)
        assert s["__interrupt__"] and not s["errors"]
    async with lifespan(app):
        g = app.state.graph
        for i in range(1, 5):
            r = await g.ainvoke(
                Command(
                    resume=dict(
                        action="revise", feedback="more beaches, fewer temples on day 1"
                    )
                ),
                config,
            )
            assert r["trace"] == s["trace"]
            if i < 4:
                assert r["revision_count"] == i and r["__interrupt__"]
                assert (
                    r["itinerary"].split("## Day 2")[1].split("## Day 3")[0]
                    == s["itinerary"].split("## Day 2")[1].split("## Day 3")[0]
                )
            else:
                assert "Revision limit" in r["final_response"]


@pytest.mark.asyncio
async def test_approve_after_restart():
    config = {"configurable": {"thread_id": str(uuid4())}}
    async with lifespan(app):
        s = await app.state.graph.ainvoke({"user_query": GOA}, config)
        assert s["__interrupt__"]
    async with lifespan(app):
        result = await app.state.graph.ainvoke(
            Command(resume={"action": "approve"}), config
        )
        assert result["approved"] and result["status"] == "completed"
