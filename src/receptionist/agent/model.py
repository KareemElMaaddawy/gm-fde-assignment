"""The chat model behind the agent."""

from langchain_openrouter import ChatOpenRouter

from receptionist.settings import Effort, Settings


def build_model(settings: Settings, effort: Effort | None = None) -> ChatOpenRouter:
    return ChatOpenRouter(
        model=settings.llm_model,
        api_key=settings.openrouter_api_key,
        base_url=settings.openrouter_base_url,
        reasoning={"effort": effort or settings.llm_effort},
        openrouter_provider={"require_parameters": True},
        timeout=settings.llm_timeout_ms,
        max_retries=0,
        # `max_retries=0` only means "no retry config of ours": the SDK then falls back to its
        # own, which retries 5xx for an hour. An explicit None is the only thing that stops it.
        model_kwargs={"retries": None},
    )
