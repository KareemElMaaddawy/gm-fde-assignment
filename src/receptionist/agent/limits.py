"""Limits on one run of the agent, spec 6.1."""

from typing import Any

from langchain.agents.middleware import ModelCallLimitMiddleware, ModelRetryMiddleware

from receptionist.agent.lines import TECHNICAL_LINE

MODEL_CALL_LIMIT = 6


def call_limit() -> ModelCallLimitMiddleware[Any, Any]:
    return ModelCallLimitMiddleware(run_limit=MODEL_CALL_LIMIT)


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
