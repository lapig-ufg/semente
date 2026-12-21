import pytest

from semente.models.registry import _reset_for_tests


@pytest.fixture(autouse=True)
def _clean_registry():
    _reset_for_tests()
    yield
    _reset_for_tests()
