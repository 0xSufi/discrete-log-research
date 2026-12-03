"""Endpoints used by browser contributors: the shared walk table and coordinator-side conjecture checks."""
from conftest import HAVE_LEAN
from dlog_rho.distributed import step_table


def _token(client, handle="guest-1"):
    return client.post("/api/workers/register", json={"contributor": handle, "name": "browser-x", "capabilities": {"mode": "browser"}}).json()["token"]


def test_walk_table_matches_python(app_client):
    task = app_client.post("/api/rho/tasks", json={"bits": 40, "seed": 3}, headers={"X-Admin-Key": "test-admin-key"}).json()
    walk = app_client.get(f"/api/rho/tasks/{task['id']}/walk").json()
    steps_a, steps_b, table = step_table(task)
    assert walk["table"] == [str(v) for v in table] and walk["steps_a"] == [str(v) for v in steps_a]
    assert app_client.get("/api/rho/tasks/999/walk").status_code == 404


def test_evaluate_conjecture(app_client):
    headers = {"Authorization": f"Bearer {_token(app_client)}"}
    true = {"title": "size", "quantity": "fb_size", "factor_base": {"kind": "lowdeg", "k": 3}, "relation": "==", "rhs": {"expr": "pow2(k)"}, "n_range": [8, 8]}
    false = {"title": "all", "quantity": "decomp2_count", "factor_base": {"kind": "lowdeg"}, "relation": "==", "rhs": {"expr": "pow2(n)"}, "n_range": [8, 9]}
    assert app_client.post("/api/conjectures/evaluate", json={"conjecture": false}).status_code == 401
    refuted = app_client.post("/api/conjectures/evaluate", json={"conjecture": false}, headers=headers).json()
    assert refuted["status"] == "falsified" and refuted["points"] == 15
    bad = app_client.post("/api/conjectures/evaluate", json={"conjecture": {"quantity": "nope"}}, headers=headers).json()
    assert bad["status"] == "invalid" and bad["points"] == 0
    proved = app_client.post("/api/conjectures/evaluate", json={"conjecture": true}, headers=headers).json()
    # without a built Lean project a true claim survives the falsifier but is not proved
    assert proved["status"] == ("proved" if HAVE_LEAN else "open"), proved
    record = app_client.get(f"/api/conjectures/{proved['id']}").json()
    assert record["contributor"] == "guest-1"


def test_model_parsing():
    from dlog_research.social import describe_model

    assert describe_model("qwen3-30b-a3b")["params"] == 30 and describe_model("qwen3-30b-a3b")["active"] == 3
    assert describe_model("qwen3.8-flash-next")["params"] is None  # version numbers are not sizes
    assert describe_model("mixtral-8x7b")["params"] == 56
    assert describe_model("gemma-2-2b-it")["size"]["key"] == "pocket"
    assert describe_model("llama-3.1-405b")["size"]["key"] == "giant"
    assert describe_model("my-model", "32B")["size"]["key"] == "mid"
    assert describe_model("human (browser)")["human"]


def test_community_and_rate_limit(app_client):
    headers = {"Authorization": f"Bearer {_token(app_client, 'dave')}"}
    spec = {"title": "all", "quantity": "decomp2_count", "factor_base": {"kind": "lowdeg"}, "relation": "==", "rhs": {"expr": "pow2(n)"}, "n_range": [8, 8]}
    assert app_client.post("/api/conjectures/evaluate", json={"conjecture": spec}, headers=headers).status_code == 201
    community = app_client.get("/api/community").json()
    dave = next(p for p in community["people"] if p["handle"] == "dave")
    earned = {b["key"] for b in dave["badges"] if b["earned"]}
    assert {"volunteer", "pioneer"} <= earned and "refuter" not in earned  # one refutation < bronze (5)
    assert community["mission"]["total"] == len([g for s in community["mission"]["stages"] for g in s["goalposts"]])
    assert all(p["handle"] != "coordinator" for p in community["people"])
    admin = {"X-Admin-Key": "test-admin-key"}
    assert app_client.put("/api/admin/settings", json={"evaluations_per_hour": 1}, headers=admin).status_code == 200
    assert app_client.post("/api/conjectures/evaluate", json={"conjecture": spec}, headers=headers).status_code == 429


def test_profiles_report_hardware_and_model(app_client):
    token = _token(app_client, "erin")
    headers = {"Authorization": f"Bearer {token}"}
    meta = {"id": "qwen3.8-flash-next", "params": None, "params_source": None, "tokens_per_s": 28.7,
            "host": {"local": False, "declared": "DGX Spark", "hardware": None}}
    hardware = {"cpu": "Test CPU", "cores": 32, "ram_gb": 92, "gpus": [{"name": "RTX 5070 Ti", "mem_gb": 16}], "kind": "gpu"}
    assert app_client.post("/api/workers/profile", json={"hardware": hardware, "llm_meta": meta}, headers=headers).status_code == 200
    assert app_client.post("/api/workers/profile", json={"hardware": {"x": "y" * 5000}}, headers=headers).status_code == 413
    erin = next(p for p in app_client.get("/api/community").json()["people"] if p["handle"] == "erin")
    assert erin["devices"][0]["kind"] == "gpu" and "RTX 5070 Ti" in erin["devices"][0]["label"]
    assert any(b["key"] == "gpu" for b in erin["badges"])


def test_task_paging_and_ladder(app_client, monkeypatch):
    admin = {"X-Admin-Key": "test-admin-key"}
    for bits in (40, 44, 48):
        app_client.post("/api/rho/tasks", json={"bits": bits, "seed": bits}, headers=admin)
    page = app_client.get("/api/rho/tasks/page", params={"limit": 2}).json()
    assert page["total"] == 3 and len(page["tasks"]) == 2 and page["tasks"][0]["bits"] == 40  # open, smallest first
    detail = app_client.get(f"/api/rho/tasks/{page['tasks'][0]['id']}").json()
    assert detail["contributors_count"] == 0 and detail["steps_estimate"] == 0
    tracks = app_client.app.state.service.tracks
    monkeypatch.setenv("DLOG_AUTO_TASKS", "1")
    monkeypatch.setenv("DLOG_TASK_LADDER", "40,44,52")
    assert tracks.queue_next_task(48) is None  # tasks still open: nothing queued
    with tracks.db.transaction() as connection:
        connection.execute("UPDATE rho_tasks SET status = 'solved', solution = '1', solved_at = '2026-01-01T00:00:00+00:00'")
    queued = tracks.queue_next_task(48)
    assert queued["bits"] == 52 and queued["status"] == "open"
    solved = app_client.get("/api/rho/tasks/page", params={"status": "solved", "limit": 2, "offset": 2}).json()
    assert solved["total"] == 3 and len(solved["tasks"]) == 1


def test_presence_and_live_throughput(app_client):
    token = app_client.post("/api/workers/register", json={"contributor": "speedy", "name": "w-1",
                                                           "capabilities": {"mode": "conjecture", "llm": "qwen3-8b"}}).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    assert app_client.post("/api/workers/profile", json={"throughput": {"tokens_per_s": "fast"}}, headers=headers).status_code == 422
    assert app_client.post("/api/workers/profile", json={"throughput": {"tokens_per_s": 31.24}}, headers=headers).status_code == 200
    # a verified result puts the contributor on the leaderboard
    spec = {"title": "all decompose", "quantity": "decomp2_count", "factor_base": {"kind": "lowdeg"}, "relation": "==",
            "rhs": {"expr": "pow2(n)"}, "n_range": [8, 8]}
    assert app_client.post("/api/conjectures/evaluate", json={"conjecture": spec}, headers=headers).json()["status"] == "falsified"
    person = next(p for p in app_client.get("/api/community").json()["people"] if p["handle"] == "speedy")
    assert person["live"] is True and person["last_seen"]
    assert person["speed"]["tokens_per_s"] == 31.2 and person["speed"]["live"] is True and person["speed"]["source"] == "live"


def test_live_power_counts_plausible_steps_only(app_client):
    from dlog_rho.distributed import step_table

    task = app_client.post("/api/rho/tasks", json={"bits": 32, "theta_bits": 4}, headers={"X-Admin-Key": "test-admin-key"}).json()
    p, q, g, h = (int(task[k]) for k in ("p", "q", "g", "h"))
    token = _token(app_client, "walker-1")
    # one genuine distinguished point, with an absurd claimed step count
    import random
    _, _, _ = step_table(task)
    while True:
        a, b = random.randrange(q), random.randrange(q)
        x = pow(g, a, p) * pow(h, b, p) % p
        if x & 15 == 0:
            break
    result = app_client.post(f"/api/rho/tasks/{task['id']}/points", json={"points": [[str(x), str(a), str(b)]], "steps": 10**11},
                             headers={"Authorization": f"Bearer {token}"}).json()
    assert result.get("accepted") == 1, result
    power = app_client.get("/api/community").json()["power"]
    assert power["walkers_live"] == 1
    assert 0 < power["steps_per_s"] <= (1 + 1) * 8 * 16 / 60  # capped at what one point makes plausible
    assert [g["label"] for g in power["pool"]] == ["CPU only"]  # a browser that reported no GPU
    assert sum(g["devices"] for g in power["pool"]) >= 1


def test_gpu_architecture_classification():
    from dlog_research.social import gpu_architecture as arch

    assert arch({"device": {"gpu": "NVIDIA GeForce RTX 5070 Ti"}}) == "Blackwell"
    assert arch({"device": {"arch": "nvidia blackwell"}}) == "Blackwell"
    assert arch({"hardware": {"gpus": [{"name": "NVIDIA A100-SXM4-80GB"}]}}) == "Ampere"
    assert arch({"hardware": {"gpus": [{"name": "NVIDIA H100 80GB HBM3"}]}}) == "Hopper"
    assert arch({"device": {"gpu": "NVIDIA GeForce RTX 4090"}}) == "Ada Lovelace"
    assert arch({"device": {"gpu": "Apple M3 Pro"}}) == "Apple silicon"
    assert arch({"device": {"gpu": "AMD Radeon RX 7900 XTX"}}) == "RDNA 3"
    assert arch({"device": {"gpu": "SwiftShader Device"}}) == "CPU only"
    assert arch({"hardware": {"kind": "workstation"}}) == "CPU only"


def test_browser_may_name_its_model(app_client):
    token = _token(app_client, "tab-model")
    ok = app_client.post("/api/workers/profile", json={"llm": "Qwen3.5-2B"}, headers={"Authorization": f"Bearer {token}"})
    assert ok.status_code == 200
    bad = app_client.post("/api/workers/profile", json={"llm": ""}, headers={"Authorization": f"Bearer {token}"})
    assert bad.status_code == 422


def test_parse_params_reads_trillions():
    from dlog_research.social import parse_params

    assert parse_params("1.1T-A55B") == {"total": 1100.0, "active": 55.0}
    assert parse_params("1T-A32B") == {"total": 1000.0, "active": 32.0}
    assert parse_params("975B-A41B") == {"total": 975.0, "active": 41.0}
    assert parse_params("500M")["total"] == 0.5
