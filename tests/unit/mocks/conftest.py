import pytest
from fastapi.testclient import TestClient

from mocks.data.seed import build_dataset
from mocks.main import create_app


@pytest.fixture(scope="session")
def dataset():
    return build_dataset()


@pytest.fixture
def app(dataset):
    """A fresh in-memory portal + ticketing per test, so write tests never see each other."""
    a = create_app(":memory:", ":memory:", auto_seed=False)
    a.state.portal.load(dataset)
    return a


@pytest.fixture
def http(app):
    return TestClient(app)
