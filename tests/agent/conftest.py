import pytest

from receptionist.agent import stub


@pytest.fixture(autouse=True)
def fast_lookup(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stub, "LOOKUP_SECONDS", 0.01)
