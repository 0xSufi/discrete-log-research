import importlib


def test_splash_hosts(tmp_path, monkeypatch):
    monkeypatch.setenv("DLOG_SPLASH_HOSTS", "example.org,www.example.org")
    monkeypatch.setenv("DLOG_PUBLIC_URL", "https://app.example.org")
    monkeypatch.setenv("DLOG_ADMIN_KEY", "k")
    monkeypatch.setenv("DLOG_GIT_FETCH_MINUTES", "0")
    from fastapi.testclient import TestClient

    from dlog_research.app import create_app

    client = TestClient(create_app(str(tmp_path / "t.db")))
    page = client.get("/", headers={"Host": "example.org"})
    assert page.status_code == 200 and "example.org" in page.text and "https://app.example.org/#/docs" in page.text
    moved = client.get("/mcp?x=1", headers={"Host": "www.example.org"}, follow_redirects=False)
    assert moved.status_code == 301 and moved.headers["location"] == "https://app.example.org/mcp?x=1"
    assert "Discrete-log research" in client.get("/", headers={"Host": "app.example.org"}).text
