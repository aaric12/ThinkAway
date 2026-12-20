import asyncio

from langchain.chat_models import init_chat_model

from .config import settings as cfg


def get_llm(temperature=0):
    if cfg.USE_MOCK_DATA and not cfg.OPENAI_API_KEY and cfg.LLM_PROVIDER == "openai":
        return None
    return init_chat_model(
        f"{cfg.LLM_PROVIDER}:{cfg.MODEL_NAME}",
        temperature=temperature,
        max_retries=0,
        timeout=cfg.TOOL_TIMEOUT_SECONDS,
    )


async def ask(prompt, data, schema=None, temperature=0, tool=None):
    import json

    from langchain_core.exceptions import OutputParserException
    from pydantic import ValidationError

    model = await asyncio.to_thread(get_llm, temperature)
    if model is None:
        return None
    if tool:
        model = model.bind_tools([tool], tool_choice=tool.name)
    elif schema:
        model = model.with_structured_output(schema)
    for attempt in range(2):
        try:
            answer = await model.ainvoke(
                [("system", prompt), ("human", json.dumps(data, default=str))]
            )
            if tool:
                return answer.tool_calls[0]["name"]
            return answer if schema else answer.content
        except (ValidationError, OutputParserException, IndexError) as exc:
            if isinstance(exc, ValidationError):
                prompt += " Invalid fields: " + str(
                    [(e["loc"], e["type"]) for e in exc.errors(include_input=False)]
                )
            prompt += "\nValidation failed. Return all required fields with the specified types."
            if attempt:
                return None
        except Exception:
            if attempt:
                raise RuntimeError("Model unavailable") from None
