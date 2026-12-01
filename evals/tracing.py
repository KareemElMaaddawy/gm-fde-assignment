"""The Langfuse client and the handler that traces the agent. What leaves is decided here."""

from typing import Any, Literal

from langfuse import Langfuse
from langfuse.langchain import CallbackHandler
from langfuse.span_filter import is_langfuse_span
from opentelemetry.sdk.trace import ReadableSpan

from receptionist.settings import LangfuseSettings

# Langfuse's default of 5 s is short for a dataset of twenty items.
TIMEOUT_S = 30


def exported(span: ReadableSpan) -> bool:
    """Not the hooks of the middleware, which are most of the spans and hold nothing of their own.
    Nor anything another library traces: only what was asked for."""
    hook = ".before_" in span.name or ".after_" in span.name
    return is_langfuse_span(span) and not hook


def open_langfuse(settings: LangfuseSettings, **more: Any) -> Langfuse:
    """`more` is for tests: an exporter and an HTTP client that send nothing."""
    return Langfuse(
        public_key=settings.public_key,
        secret_key=settings.secret_key.get_secret_value(),
        base_url=settings.base_url,
        timeout=TIMEOUT_S,
        should_export_span=exported,
        **more,
    )


class Handler(CallbackHandler):
    """The text of an exception from a tool can quote the database. Its type cannot.

    `mask_otel_spans` would not do: the text is also the status of the span. The method is private,
    so a test pins it.
    """

    def _get_error_level_and_status_message(
        self, error: BaseException
    ) -> tuple[Literal["DEFAULT", "ERROR"], str]:
        level, _ = super()._get_error_level_and_status_message(error)
        return level, type(error).__name__


def handler(settings: LangfuseSettings) -> Handler:
    return Handler(public_key=settings.public_key)
