import pytest
from fastapi.testclient import TestClient

from app.clients.portal import PortalClient
from app.clients.ticketing import TicketingClient
from mocks.data.seed import build_dataset
from mocks.main import create_app


@pytest.fixture(scope="session")
def dataset():
    return build_dataset()


@pytest.fixture
def mock_app(dataset):
    a = create_app(":memory:", ":memory:", auto_seed=False)
    a.state.portal.load(dataset)
    return a


@pytest.fixture
def portal(mock_app):
    return PortalClient("http://mocks/portal", client=TestClient(mock_app))


@pytest.fixture
def ticketing(mock_app):
    return TicketingClient("http://mocks/ticketing", client=TestClient(mock_app))
