import pytest

from llm_security_lab.database import Shop
from llm_security_lab.scenarios import load_scenarios


@pytest.fixture
def shop():
    with Shop() as db:
        yield db


@pytest.fixture
def cases():
    return {s.id: s for s in load_scenarios()}
