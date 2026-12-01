from collections.abc import Iterator

import pytest

from tests.evals.fakes import FakeLangfuse

# The calls are played on the real files. Without them these tests skip, so they count as not run.
from tests.realdata.conftest import loaded, raw

__all__ = ["loaded", "raw"]


@pytest.fixture
def langfuse() -> Iterator[FakeLangfuse]:
    fake = FakeLangfuse()
    yield fake
    fake.close()
