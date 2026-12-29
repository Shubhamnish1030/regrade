import pytest

from oyi import make_documents, store


@pytest.fixture(autouse=True)
def throwaway_data(tmp_path, monkeypatch):
    """Every test gets its own empty projects folder, never the real one."""
    monkeypatch.setattr(store, "PROJECTS", tmp_path / "projects")


@pytest.fixture
def clinic():
    """The demo project with its 50 made-up notes. Returns its id."""
    make_documents.install()
    return make_documents.PROJECT_ID
