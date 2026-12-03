from dlog_research.analytics import classify_device, classify_path


def test_classifiers():
    assert classify_path("GET", "/") == "page"
    assert classify_path("POST", "/mcp") == "mcp"
    assert classify_path("GET", "/api/community") == "api"
    assert classify_path("GET", "/api/admin/overview") is None
    assert classify_path("GET", "/static/app.js") is None
    assert classify_device("Mozilla/5.0 (iPhone) Mobile Safari") == "mobile"
    assert classify_device("Googlebot/2.1") == "bot"
    assert classify_device("python-httpx/0.28") == "app"
    assert classify_device("Mozilla/5.0 (Windows NT 10.0) Chrome/157") == "desktop"


def test_traffic_report_counts_countries_without_storing_ips(app_client):
    for ip, country in (("1.1.1.1", "IT"), ("2.2.2.2", "IT"), ("3.3.3.3", "JP")):
        app_client.get("/", headers={"CF-Connecting-IP": ip, "CF-IPCountry": country, "User-Agent": "Mozilla/5.0 Chrome"})
    app_client.get("/", headers={"CF-Connecting-IP": "1.1.1.1", "CF-IPCountry": "IT", "User-Agent": "Mozilla/5.0 Chrome"})
    assert app_client.get("/api/admin/analytics").status_code in (401, 403)
    report = app_client.get("/api/admin/analytics?days=7", headers={"X-Admin-Key": "test-admin-key"}).json()
    assert report["kpis"]["visitors_today"] == 3 and report["kpis"]["views_today"] == 4
    assert {c["country"]: c["visitors"] for c in report["countries"]} == {"IT": 2, "JP": 1}
    db = app_client.app.state.service.db
    with db.read() as connection:
        stored = " ".join(str(v) for row in connection.execute("SELECT * FROM traffic") for v in tuple(row))
    assert "1.1.1.1" not in stored and "Chrome" not in stored
