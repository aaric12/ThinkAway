import asyncio
import json
import math
import re
from contextvars import ContextVar

import httpx
from langchain.chat_models import init_chat_model
from langchain_core.exceptions import OutputParserException
from pydantic import ValidationError

from .config import settings as cfg
from .observability import inference
from .quota import Limit

workflow_client = ContextVar("workflow_client", default=None)


class ModelError(RuntimeError):
    """Only fixed, safe messages may cross the API boundary."""


class ModelRateLimit(ModelError):
    """An external model provider rejected this request with HTTP 429."""


def get_llm(temperature=0):
    if cfg.keyless:
        return None
    options = dict(
        temperature=temperature, max_retries=0, timeout=cfg.TOOL_TIMEOUT_SECONDS
    )
    if client := workflow_client.get():
        options["http_async_client"] = client
    if cfg.LLM_PROVIDER == "groq":
        from langchain_groq import ChatGroq

        if not cfg.GROQ_API_KEY.strip():
            raise ModelError("Groq requires GROQ_API_KEY on the server.")
        if cfg.MODEL_NAME.startswith("openai/gpt-oss-"):
            options["reasoning_effort"] = "low"
        return ChatGroq(
            model=cfg.MODEL_NAME, api_key=cfg.GROQ_API_KEY.strip(), **options
        )
    if cfg.LLM_PROVIDER == "openai":
        options["api_key"] = cfg.OPENAI_API_KEY.strip()
    return init_chat_model(cfg.MODEL_NAME, model_provider=cfg.LLM_PROVIDER, **options)


_SECRET = re.compile(
    r"(?i)postgres(?:ql)?://[^\s]+|(?:gsk_|sk-|lsv2_(?:pt|sk)_)[a-z0-9_-]{12,}"
    r"|\b(?:password|session[_ -]?token|api[_ -]?key|authorization|thinkaway_session)\s*[:=]\s*\S+"
    r"|\bbearer\s+[a-z0-9._~-]{8,}"
)


def contains_secret(text):
    return bool(_SECRET.search(text)) or any(
        secret and secret in text
        for secret in (
            cfg.GROQ_API_KEY,
            cfg.OPENAI_API_KEY,
            cfg.SERPAPI_KEY,
            cfg.LANGSMITH_API_KEY,
            cfg.AMADEUS_CLIENT_SECRET,
            cfg.DATABASE_URL,
        )
    )


def redact(text):
    for key in (
        cfg.GROQ_API_KEY,
        cfg.OPENAI_API_KEY,
        cfg.SERPAPI_KEY,
        cfg.LANGSMITH_API_KEY,
        cfg.AMADEUS_CLIENT_SECRET,
        cfg.DATABASE_URL,
    ):
        if key:
            text = text.replace(key, "[private]")
    text = _SECRET.sub("[private]", text)
    return re.sub(
        r"(?i)\b(?:password|session[_ -]?token|thinkaway_session|api[_ -]?key|bearer)\b[^\n]*|"
        r"(?<!\d)(?:\+\d{1,3}[ -]?)?\d{3}[ -]?\d{3}[ -]?\d{4}\b|"
        r"\b[\w.+-]+@[\w.-]+\.[a-z]+|\b(?:gsk_|sk-)[\w-]{12,}",
        "[private]",
        text,
    )


def clean_data(value):
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, list):
        return [clean_data(v) for v in value]
    if isinstance(value, dict):
        private = {
            "password",
            "current_password",
            "new_password",
            "session_token",
            "email",
            "user_id",
            "cookie",
            "authorization",
        }
        return {k: clean_data(v) for k, v in value.items() if k.lower() not in private}
    return value


async def ask(prompt, data, schema=None, temperature=0, tool=None, max_tokens=1024):
    if tool and schema:
        raise ValueError("Tool and schema calls must be separate")
    try:
        model = await asyncio.to_thread(get_llm, temperature)
        if model is None:
            return None
        groq = cfg.LLM_PROVIDER == "groq"
        if tool:
            prompt += "\nCall the tool exactly once with tool_arguments unchanged."
            model = model.bind_tools(
                [tool], tool_choice="required" if groq else tool.name
            )
        elif schema:
            if groq:
                model = model.with_structured_output(
                    schema, method="json_schema", strict=False
                )
            else:
                model = model.with_structured_output(schema)
        if groq or workflow_client.get():
            model = model.bind(max_tokens=max_tokens)
    except ModelError:
        raise
    except Exception:
        raise ModelError("Model configuration unavailable.") from None

    prompt = redact(prompt)
    payload = json.dumps(clean_data(data), default=str, ensure_ascii=False)
    for attempt in range(2):
        delay = 0.5
        try:
            with inference(cfg.LLM_PROVIDER, attempt):
                async with asyncio.timeout(cfg.TOOL_TIMEOUT_SECONDS):
                    answer = await model.ainvoke(
                        [("system", prompt), ("human", payload)]
                    )
                if schema:
                    return schema.model_validate(answer)
                if tool:
                    if (
                        len(answer.tool_calls) != 1
                        or answer.tool_calls[0]["name"] != tool.name
                    ):
                        raise OutputParserException("Invalid tool selection")
                    if "tool_arguments" in data:
                        supplied = {
                            k: v
                            for k, v in answer.tool_calls[0]["args"].items()
                            if v is not None
                        }
                        if supplied != data["tool_arguments"]:
                            raise OutputParserException(
                                "Tool arguments differ from trip constraints"
                            )
                    # Execute only normalized server arguments, never model-supplied overrides.
                    return tool.name
                if (
                    not isinstance(answer.content, str)
                    or not answer.content.strip()
                    or answer.response_metadata.get("finish_reason") == "length"
                ):
                    raise OutputParserException("Incomplete text")
                return answer.content.strip()
        except (ValidationError, OutputParserException):
            if attempt:
                if cfg.keyless:
                    return None
                raise ModelError(
                    "The model returned an invalid response. Please retry."
                ) from None
            prompt += "\nValidation failed. Return the complete response with the requested types."
        except Exception as exc:
            # Provider SDKs wrap HTTP hook rejections in a connection error.
            if isinstance(exc, Limit):
                raise
            if isinstance(exc.__cause__, Limit):
                raise exc.__cause__ from None
            status = getattr(exc, "status_code", None)
            if status in (401, 403):
                raise ModelError(
                    "Model access denied. Check the server credentials and permissions."
                ) from None
            transient = (
                isinstance(exc, (TimeoutError, httpx.TransportError))
                or status in (408, 409, 429)
                or (status and status >= 500)
            )
            if groq:
                from groq import APIConnectionError

                transient = transient or isinstance(exc, APIConnectionError)
                if status == 400 and getattr(exc, "code", None) in {
                    "json_validate_failed",
                    "tool_use_failed",
                }:
                    transient = True
                    prompt += "\nReturn only the requested schema or tool call."
            elif isinstance(exc.__cause__, httpx.TransportError):
                transient = True
            if status == 429:
                retry = exc.response.headers.get("retry-after", "")
                try:
                    seconds = float(retry)
                    if math.isfinite(seconds):
                        delay = max(delay, seconds)
                except ValueError:
                    pass
                if attempt or delay > 5:
                    raise ModelRateLimit(
                        "Model rate limit reached. Please retry later."
                    ) from None
            if attempt or not transient:
                raise ModelError("Model unavailable") from None
        await asyncio.sleep(delay)
