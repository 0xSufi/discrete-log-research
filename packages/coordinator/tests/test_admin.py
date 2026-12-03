"""Admin API: authentication, settings, moderation."""
ADMIN = {"X-Admin-Key": "test-admin-key"}


def _register(client, handle, name="worker-1"):
    return client.post("/api/workers/register", json={"contributor": handle, "name": name}).json()


def test_admin_key_required_and_lockout(app_client):
    assert app_client.get("/api/admin/overview").status_code == 403
    for _ in range(10):
        assert app_client.get("/api/admin/overview", headers={"X-Admin-Key": "nope"}).status_code == 403
    assert app_client.get("/api/admin/overview", headers=ADMIN).status_code == 429  # locked out, even with the right key


def test_settings_apply_live(app_client):
    overview = app_client.get("/api/admin/overview", headers=ADMIN).json()
    assert {s["key"] for s in overview["settings"]} >= {"registration_open", "announcement"}
    assert app_client.put("/api/admin/settings", json={"registration_open": "no"}, headers=ADMIN).status_code == 422
    assert app_client.put("/api/admin/settings", json={"task_ladder": "64,200"}, headers=ADMIN).status_code == 422
    app_client.put("/api/admin/settings", json={"registration_open": False, "announcement": "Maintenance at 6pm"}, headers=ADMIN)
    assert app_client.post("/api/workers/register", json={"contributor": "xavier", "name": "worker-y"}).status_code == 403
    assert app_client.get("/api/dashboard").json()["announcement"] == "Maintenance at 6pm"
    log = app_client.get("/api/admin/overview", headers=ADMIN).json()["log"]
    assert log[0]["action"] == "settings"


def test_ban_revoke_and_purge(app_client):
    creds = _register(app_client, "mallory")
    auth = {"Authorization": f"Bearer {creds['token']}"}
    assert app_client.post("/api/workers/heartbeat", headers=auth).status_code == 200
    app_client.post("/api/admin/contributors/mallory/ban", json={"reason": "spam"}, headers=ADMIN)
    assert app_client.post("/api/workers/heartbeat", headers=auth).status_code == 403
    assert app_client.post("/api/workers/register", json={"contributor": "mallory", "name": "worker-z"}).status_code == 403
    app_client.post("/api/admin/contributors/mallory/unban", headers=ADMIN)
    assert app_client.post("/api/workers/heartbeat", headers=auth).status_code == 200
    app_client.post(f"/api/admin/workers/{creds['worker_id']}/revoke", headers=ADMIN)
    assert app_client.post("/api/workers/heartbeat", headers=auth).status_code == 401
    people = app_client.get("/api/admin/contributors", headers=ADMIN).json()
    assert next(p for p in people if p["handle"] == "mallory")["workers"][0]["revoked"]
    assert app_client.delete("/api/admin/contributors/mallory", headers=ADMIN).status_code == 200
    assert all(p["handle"] != "mallory" for p in app_client.get("/api/admin/contributors", headers=ADMIN).json())
    assert app_client.delete("/api/admin/contributors/coordinator", headers=ADMIN).status_code == 404


def test_delete_open_task_only(app_client):
    task = app_client.post("/api/rho/tasks", json={"bits": 40, "seed": 1}, headers=ADMIN).json()
    assert app_client.delete(f"/api/admin/tasks/{task['id']}", headers=ADMIN).status_code == 200
    assert app_client.get(f"/api/rho/tasks/{task['id']}").status_code == 404
