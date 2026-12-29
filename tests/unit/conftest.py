import pytest

from app.agent import ReportingAgent
from app.config import Settings
from app.llm import OfflineModel
from app.seed import seed
from app.store import MemoryStore

CHANGE_LEAD = "CL-001"
CARE_LEAD = "TL-CARE"
ENG_LEAD = "TL-ENG"
SPONSOR = "EX-001"


@pytest.fixture
def store():
    s = MemoryStore()
    seed(s)
    return s


@pytest.fixture
def settings():
    return Settings(model_provider="offline", low_use_threshold=20, max_agent_steps=4)


@pytest.fixture
def agent(store, settings):
    return ReportingAgent(store, OfflineModel(), settings)
