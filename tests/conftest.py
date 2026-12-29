import pytest

from oyi import store


@pytest.fixture(autouse=True)
def throwaway_data(tmp_path, monkeypatch):
    """Every test gets its own empty data folder, never the real one."""
    monkeypatch.setattr(store, "DOCUMENTS", tmp_path / "documents.json")
    monkeypatch.setattr(store, "DEMO_TRUTH", tmp_path / "demo_truth.json")
    monkeypatch.setattr(store, "TESTS", tmp_path / "tests.json")
    monkeypatch.setattr(store, "INSTRUCTIONS", tmp_path / "instructions.json")
    monkeypatch.setattr(store, "RUNS", tmp_path / "runs")
