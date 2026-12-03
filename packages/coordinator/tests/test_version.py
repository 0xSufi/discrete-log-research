from dlog_research.version import _web_url


def test_web_url_from_remotes():
    assert _web_url("git@github.com:0xSufi/discrete-log-research.git") == "https://github.com/0xSufi/discrete-log-research"
    assert _web_url("git@noma.github.com:0xSufi/discrete-log-research.git") == "https://github.com/0xSufi/discrete-log-research"
    assert _web_url("https://github.com/0xSufi/discrete-log-research") == "https://github.com/0xSufi/discrete-log-research"
    assert _web_url("https://gitlab.com/x/y.git") is None


def test_version_endpoint_reports_a_commit(app_client):
    info = app_client.get("/api/version").json()
    assert "sha" in info  # None outside a git checkout; inside one, the latest main commit
    if info["sha"]:
        assert len(info["short"]) == 7 and info["sha"].startswith(info["short"])
