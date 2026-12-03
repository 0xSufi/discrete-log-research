"""Shared test fixtures for every package (run `pytest` from the repository root)."""
import os
import shutil
from pathlib import Path

import pytest

os.environ.setdefault("DLOG_ADMIN_KEY", "test-admin-key")
os.environ.setdefault("DLOG_AUTO_TASKS", "0")  # tests create tasks explicitly; test_task_ladder enables it
os.environ.setdefault("DLOG_MODEL_DIRECTORY", "")  # never fetch the model directory in tests
os.environ.setdefault("DLOG_GIT_FETCH_MINUTES", "0")  # nor git fetch
LAKE = shutil.which("lake") or str(Path.home() / ".elan" / "bin" / "lake")
HAVE_LEAN = Path(LAKE).exists() and (Path(__file__).resolve().parent / "lean" / ".lake" / "build").exists()


@pytest.fixture
def app_client(tmp_path):
    from fastapi.testclient import TestClient

    from dlog_research.app import create_app

    app = create_app(str(tmp_path / "test.db"))
    with TestClient(app) as client:
        yield client


def register(client, contributor, name):
    response = client.post("/api/workers/register", json={"contributor": contributor, "name": name})
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['token']}"}
