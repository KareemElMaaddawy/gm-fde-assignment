"""The spec's voice design rests on these properties of the installed packages."""

import pytest
from livekit.agents import inference
from livekit.plugins import langchain, openai


def test_transcription_model_streams_partial_text() -> None:
    stt = openai.STT(model="gpt-live-transcribe", api_key="unused")

    assert stt.capabilities.streaming
    assert stt.capabilities.interim_results


def test_turn_detector_is_the_local_model() -> None:
    assert inference.TurnDetector(version="v1-mini").model == "turn-detector-v1-mini"


def test_adapter_refuses_stream_modes_it_would_not_filter() -> None:
    with pytest.raises(ValueError, match="Unsupported stream mode"):
        langchain.LLMAdapter(graph=None, stream_mode="updates")  # type: ignore[arg-type]
