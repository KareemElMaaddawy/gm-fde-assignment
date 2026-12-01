"""Limits on one run of the agent, spec 6.1."""

from typing import Any

from langchain.agents.middleware import (
    ModelCallLimitMiddleware,
    ModelRetryMiddleware,
    hook_config,
)
from langchain_core.messages import AIMessage
from langgraph.runtime import Runtime

from receptionist.agent.lines import TECHNICAL_LINE

MODEL_CALL_LIMIT = 6


class CallLimit(ModelCallLimitMiddleware[Any, Any]):
    """The library ends the run with "Model call limits exceeded" as the model's reply, which would
    be spoken."""

    @hook_config(can_jump_to=["end"])
    async def abefore_model(self, state: Any, runtime: Runtime[Any]) -> dict[str, Any] | None:
        update = await super().abefore_model(state, runtime)
        return {**update, "messages": [AIMessage(TECHNICAL_LINE)]} if update else None


def call_limit() -> CallLimit:
    return CallLimit(run_limit=MODEL_CALL_LIMIT)


def retry() -> ModelRetryMiddleware[Any, Any]:
    # `retry_on` everything: an error it rejects skips `on_failure` and ends the run silent.
    # A short delay keeps two 8 s requests inside the 20 s run limit.
    return ModelRetryMiddleware(
        max_retries=1,
        retry_on=(Exception,),
        on_failure=lambda _: TECHNICAL_LINE,
        initial_delay=0.25,
        jitter=False,
    )
