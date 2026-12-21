"""Export only measurements constructed here, never serialized graph state."""

import asyncio
import logging
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from functools import lru_cache, wraps
from uuid import uuid4

from langchain_core.callbacks import get_usage_metadata_callback
from langgraph.errors import GraphInterrupt
from langsmith import Client

from .config import settings

_current = ContextVar("thinkaway_span", default=None)
_pending = set()
_verification = ContextVar("synthetic_runs", default=None)


@contextmanager
def synthetic_runs():
    """Collect only generated identifiers and operation names for readback."""
    ids = {}
    token = _verification.set(ids)
    try:
        yield ids
    finally:
        _verification.reset(token)


_SERVICES = ("flight", "hotel", "weather", "budget", "itinerary")
log = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _client():
    return Client(
        api_key=settings.LANGSMITH_API_KEY,
        timeout_ms=5000,
        auto_batch_tracing=False,
        omit_traced_runtime_info=True,
        hide_inputs=True,
        hide_outputs=True,
    )


async def _send(rows):
    try:
        await asyncio.to_thread(lambda: _client().batch_ingest_runs(create=rows))
    except Exception:
        log.warning("LangSmith export unavailable")


async def flush():
    local = [task for task in _pending if task.get_loop() is asyncio.get_running_loop()]
    if local:
        await asyncio.wait(local, timeout=8)


@contextmanager
def span(name, kind="chain", *, root=False):
    parent = _current.get()
    if not (settings.LANGSMITH_TRACING and settings.LANGSMITH_API_KEY) or (
        not parent and not root
    ):
        yield {}
        return
    now = datetime.now(timezone.utc)
    uid = uuid4()
    order = now.strftime("%Y%m%dT%H%M%S%fZ") + str(uid)
    rows, previous = parent or ([], None)
    meta = {}
    row = dict(
        id=uid,
        name=name,
        run_type=kind,
        inputs={},
        outputs={},
        session_name=settings.LANGSMITH_PROJECT,
        start_time=now,
        trace_id=previous["trace_id"] if previous else uid,
        dotted_order=previous["dotted_order"] + "." + order if previous else order,
        tags=["thinkaway", "langgraph", kind],
        extra={"metadata": meta},
    )
    verification = _verification.get()
    if verification is not None:
        row["tags"].append("synthetic")
        verification[str(uid)] = name
    if previous:
        row["parent_run_id"] = previous["id"]
    rows.append(row)
    token = _current.set((rows, row))
    try:
        yield meta
    except GraphInterrupt:
        meta["status"] = "awaiting_approval"
        raise
    except BaseException as error:
        row["error"] = (
            "timeout" if isinstance(error, TimeoutError) else "operation failed"
        )
        raise
    finally:
        _current.reset(token)
        row["end_time"] = datetime.now(timezone.utc)
        if not previous and len(_pending) < 16:
            task = asyncio.create_task(_send(rows))
            _pending.add(task)
            task.add_done_callback(_pending.discard)


def agent(fn, name=None):
    label = name or fn.__name__

    @wraps(fn)
    async def measured(state):
        with span(label) as meta:
            result = await fn(state)
            if isinstance(result, dict):
                if label == "supervisor":
                    meta["routes"] = [
                        a
                        for a in _SERVICES
                        if a in (result.get("selected_agents") or [])
                    ]
                    meta["clarification"] = bool(result.get("needs_clarification"))
                if result.get("errors"):
                    meta["issues"] = len(result["errors"])
            return result

    return measured


@contextmanager
def inference(provider, attempt):
    if not _current.get():
        yield
        return
    provider = provider if provider in ("groq", "openai") else "other"
    with span(provider + ".chat", "llm") as meta, get_usage_metadata_callback() as cb:
        meta.update(ls_provider=provider, attempt=attempt + 1, retry=bool(attempt))
        try:
            yield
        finally:
            usage = cb.usage_metadata
            if usage:
                counts = {
                    key: sum(
                        v.get(key, 0)
                        for v in usage.values()
                        if isinstance(v.get(key), int)
                    )
                    for key in ("input_tokens", "output_tokens", "total_tokens")
                }
                _current.get()[1]["extra"]["usage_metadata"] = counts
                meta.update(counts)
