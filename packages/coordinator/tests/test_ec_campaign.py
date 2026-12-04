"""The per-curve rho improvement campaign: seeding, claim, verification, acceptance rule."""
from conftest import register
from dlog_rho.curves import CURVES


def _ec_metrics(cases, *, candidate_rate=0.5):
    """Fabricated per-case walk telemetry: candidate uses half the ops per step of the parent."""
    rows = []
    for i, case in enumerate(cases):
        steps = 20000
        rows.append({"id": case["id"],
                     "parent_ops": 3 * steps + i, "parent_steps": steps, "parent_dps": 78,
                     "candidate_ops": int(3 * steps * candidate_rate) + i, "candidate_steps": steps,
                     "candidate_dps": 78})
    return {"cases": rows}


def test_curve_campaigns_seeded(app_client):
    rho = app_client.get("/api/rho").json()
    campaigns = {c["kind"]: c for c in rho["curve_campaigns"]}
    assert set(campaigns) == set(CURVES)
    for kind, campaign in campaigns.items():
        assert campaign["description"].startswith("EC r-adding walk baseline")
        experiment = app_client.get(f"/api/rho/experiments/{campaign['champion_id']}").json()
        assert experiment["kind"] == kind and experiment["status"] == "baseline"
        assert "STEP_TARGET" in experiment["source"]


def test_ec_improve_claim_and_acceptance(app_client):
    author = register(app_client, "alice", "author")
    verifier = register(app_client, "bob", "verifier")
    job = app_client.post("/api/rho/claim", params={"kinds": "ec-improve"}, headers=author).json()["job"]
    assert job["kind"] == "rho-improve"
    payload = job["payload"]
    assert payload["suite_id"].startswith("rho-ec-") and payload["curve"] in CURVES
    assert payload["public_cases"][0]["kind"] == payload["curve"]
    assert "telemetry" in payload["research_brief"] or "(steps << 32)" in payload["research_brief"]
    # the author cannot claim the verification of their own candidate
    candidate = payload["parent_source"].replace("THETA_BITS = 8", "THETA_BITS = 9")
    done = app_client.post(f"/api/rho/jobs/{job['job_id']}/complete", headers=author,
                           json={"outcome": "completed", "description": "theta 2^-9", "source": candidate,
                                 "metrics": {}}).json()
    assert done["status"] == "pending"
    assert app_client.post("/api/rho/claim", params={"kinds": "verify"}, headers=author).json()["job"] is None
    vjob = app_client.post("/api/rho/claim", params={"kinds": "verify"}, headers=verifier).json()["job"]
    assert vjob["payload"]["curve"] == payload["curve"]
    assert vjob["payload"]["hidden_cases"][0]["kind"] == payload["curve"]
    verdict = app_client.post(f"/api/rho/jobs/{vjob['job_id']}/complete", headers=verifier,
                              json={"outcome": "completed",
                                    "metrics": _ec_metrics(vjob["payload"]["hidden_cases"])}).json()
    assert verdict["status"] == "accepted", verdict
    assert verdict["ops_ratio"] > 1.9
    rho = app_client.get("/api/rho").json()
    campaigns = {c["kind"]: c for c in rho["curve_campaigns"]}
    assert campaigns[payload["curve"]]["champion_id"] == done["experiment_id"]
    # other curves keep their baseline champion; the safe-prime campaign is untouched
    for kind, campaign in campaigns.items():
        if kind != payload["curve"]:
            assert campaign["champion_id"] != done["experiment_id"]
    assert rho["champion_id"] != done["experiment_id"]


def test_ec_verification_rejects_bad_telemetry(app_client):
    author = register(app_client, "alice", "author")
    verifier = register(app_client, "bob", "verifier")
    job = app_client.post("/api/rho/claim", params={"kinds": "improve-p256"}, headers=author).json()["job"]
    assert job["payload"]["curve"] == "p256"
    app_client.post(f"/api/rho/jobs/{job['job_id']}/complete", headers=author,
                    json={"outcome": "completed", "description": "x", "source": job["payload"]["parent_source"] + "\n# tweak",
                          "metrics": {}})
    vjob = app_client.post("/api/rho/claim", params={"kinds": "verify"}, headers=verifier).json()["job"]
    metrics = _ec_metrics(vjob["payload"]["hidden_cases"])
    metrics["cases"][0]["candidate_steps"] = metrics["cases"][0]["candidate_ops"] + 1  # steps > ops: impossible
    response = app_client.post(f"/api/rho/jobs/{vjob['job_id']}/complete", headers=verifier,
                               json={"outcome": "completed", "metrics": metrics})
    assert response.status_code == 422
    # the rejected submission rolled back: the verifier still holds the lease and can resubmit;
    # a weak ratio is a normal rejection, and the champion does not move
    weak = _ec_metrics(vjob["payload"]["hidden_cases"], candidate_rate=0.99)
    verdict = app_client.post(f"/api/rho/jobs/{vjob['job_id']}/complete", headers=verifier,
                              json={"outcome": "completed", "metrics": weak}).json()
    assert verdict["status"] == "rejected"
    campaigns = {c["kind"]: c for c in app_client.get("/api/rho").json()["curve_campaigns"]}
    assert campaigns["p256"]["champion_id"] == job["payload"]["parent_experiment_id"]


def test_ec_improve_alias_and_unknown_curve(app_client):
    worker = register(app_client, "carol", "w")
    job = app_client.post("/api/rho/claim", params={"kinds": "improve-secp256r1"}, headers=worker).json()["job"]
    assert job is not None and job["payload"]["curve"] == "p256"
    assert app_client.post("/api/rho/claim", params={"kinds": "improve-nosuchcurve"},
                           headers=worker).json()["job"] is None
