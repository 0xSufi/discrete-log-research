"""Coordinator side of the discovery (conjecture) and rho-v1 tracks.

Separate tables keep the original safe-prime campaign untouched.  The coordinator never trusts a
worker's verdict for anything that earns points:

* a *falsified* conjecture is re-evaluated on its counterexample instance in Python;
* a *proved* conjecture is re-rendered from its parsed spec and re-checked with Lake here;
* rho-v1 acceptance is recomputed from the verifier's per-case operation counts;
* distinguished points are checked (g^a h^b = x, x distinguished) before they are stored, and a
  collision's logarithm is checked with pow(g, x, p) == h; curve tasks (secp256k1, p256, p384)
  verify a
  deterministic sample of points plus both sides of every collision, and a collision's
  logarithm is checked with encode(x*G) == h.
"""
from __future__ import annotations

import hashlib
import math
import os
import random
import secrets
import shutil
import time
import uuid
from collections import deque
from importlib.resources import files
from typing import Any

EVALUATIONS_PER_HOUR = 20  # hand-written conjectures checked by the coordinator, per contributor

TRACK_SCHEMA = """
CREATE TABLE IF NOT EXISTS conjectures (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    author_id INTEGER NOT NULL REFERENCES contributors(id),
    worker_id TEXT REFERENCES workers(id),
    title TEXT NOT NULL,
    statement TEXT NOT NULL DEFAULT '',
    spec_json TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('falsified', 'survived', 'proved', 'open', 'invalid')),
    claimed_status TEXT NOT NULL,
    counterexample_json TEXT NOT NULL DEFAULT 'null',
    falsification_json TEXT NOT NULL DEFAULT '{}',
    lean_statement TEXT,
    proof_tactic TEXT,
    proof_file TEXT,
    proof_scope TEXT NOT NULL DEFAULT 'instances',  -- 'instances' or 'general' (universally quantified)
    axioms_json TEXT NOT NULL DEFAULT '[]',
    attempts_json TEXT NOT NULL DEFAULT '[]',
    model TEXT NOT NULL DEFAULT '',
    seeds_json TEXT NOT NULL DEFAULT '[]',
    server_note TEXT NOT NULL DEFAULT '',
    points INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS rho_experiments (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    parent_id INTEGER REFERENCES rho_experiments(id),
    author_id INTEGER NOT NULL REFERENCES contributors(id),
    author_worker_id TEXT REFERENCES workers(id),
    verifier_worker_id TEXT REFERENCES workers(id),
    kind TEXT NOT NULL DEFAULT 'safe-prime',  -- 'safe-prime' or a curve key from dlog_rho.curves
    description TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    model TEXT NOT NULL DEFAULT '',
    public_metrics_json TEXT NOT NULL DEFAULT '{}',
    verification_metrics_json TEXT NOT NULL DEFAULT '{}',
    ops_ratio REAL,
    ci_low REAL,
    ci_high REAL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT
);

CREATE TABLE IF NOT EXISTS rho_campaign (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    champion_id INTEGER NOT NULL REFERENCES rho_experiments(id),
    min_ratio REAL NOT NULL,
    created_at TEXT NOT NULL
);

-- one champion lineage per registered curve (the safe-prime campaign keeps rho_campaign)
CREATE TABLE IF NOT EXISTS rho_curve_campaign (
    kind TEXT PRIMARY KEY,
    champion_id INTEGER NOT NULL REFERENCES rho_experiments(id)
);

CREATE TABLE IF NOT EXISTS rho_jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK (kind IN ('rho-improve', 'rho-verify')),
    status TEXT NOT NULL CHECK (status IN ('pending', 'leased', 'completed', 'failed')),
    experiment_id INTEGER REFERENCES rho_experiments(id),
    parent_id INTEGER REFERENCES rho_experiments(id),
    worker_id TEXT REFERENCES workers(id),
    payload_json TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    attempts INTEGER NOT NULL DEFAULT 0,
    lease_expires REAL,
    created_at TEXT NOT NULL,
    completed_at TEXT
);

CREATE TABLE IF NOT EXISTS rho_tasks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL DEFAULT 'safe-prime',  -- 'safe-prime' or a curve key from dlog_rho.curves
    bits INTEGER NOT NULL,
    p TEXT NOT NULL, q TEXT NOT NULL, g TEXT NOT NULL, h TEXT NOT NULL,
    r INTEGER NOT NULL,
    theta_bits INTEGER NOT NULL,
    walk_seed TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('open', 'solved')),
    solution TEXT,
    solved_by TEXT REFERENCES workers(id),
    points_count INTEGER NOT NULL DEFAULT 0,
    steps_total INTEGER NOT NULL DEFAULT 0,
    collisions INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    solved_at TEXT
);

CREATE TABLE IF NOT EXISTS rho_points (
    task_id INTEGER NOT NULL REFERENCES rho_tasks(id),
    x TEXT NOT NULL,
    a TEXT NOT NULL,
    b TEXT NOT NULL,
    worker_id TEXT NOT NULL REFERENCES workers(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY (task_id, x)
);

CREATE TABLE IF NOT EXISTS rho_contributions (
    task_id INTEGER NOT NULL REFERENCES rho_tasks(id),
    worker_id TEXT NOT NULL REFERENCES workers(id),
    points INTEGER NOT NULL DEFAULT 0,
    steps INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (task_id, worker_id)
);

CREATE INDEX IF NOT EXISTS idx_conjectures_status ON conjectures(status, id DESC);
CREATE INDEX IF NOT EXISTS idx_rho_jobs_claim ON rho_jobs(status, kind, lease_expires);
"""

POINTS_PROVED = 30
POINTS_PROVED_GENERAL = 60  # a universally quantified (general-form) Lean proof
POINTS_FALSIFIED = 15
POINTS_RHO_ACCEPTED = 100
POINTS_RHO_VERIFIED_EXPERIMENT = 10
POINTS_RHO_VERIFICATION = 2
POINTS_DP_COLLISION = 20
DP_POINTS_PER_CREDIT = 50  # one ranking point per 50 verified distinguished points


def _int(value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError("boolean is not an integer")
    return int(value)


class TrackService:
    def __init__(self, parent: Any, min_ratio: float = 1.03, lean_check: bool | None = None):
        from .service import dumps, loads, utc_now  # local import to avoid a cycle

        self.parent = parent
        self.db = parent.db
        self.dumps, self.loads, self.now = dumps, loads, utc_now
        self.min_ratio = min_ratio
        self._walk_cache: dict[int, dict[str, Any]] = {}
        import threading

        self._evaluating = threading.Lock()
        self._evaluations: dict[Any, list[float]] = {}
        self._step_log: deque[tuple[float, int, str]] = deque()  # (time, steps, worker) of recent submissions
        self.power_history: deque[tuple[float, float, float]] = deque(maxlen=180)  # (time, steps/s, tok/s)
        self._power_lock = threading.Lock()
        if lean_check is None:
            from dlog_discovery.lean_gen import lean_available

            lean_check = lean_available()
        self.lean_check = lean_check
        with self.db.read() as connection:
            connection.executescript(TRACK_SCHEMA)
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(rho_tasks)")}
            if "kind" not in columns:  # databases created before the secp256k1 track
                connection.execute("ALTER TABLE rho_tasks ADD COLUMN kind TEXT NOT NULL DEFAULT 'safe-prime'")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(rho_experiments)")}
            if "kind" not in columns:
                connection.execute("ALTER TABLE rho_experiments ADD COLUMN kind TEXT NOT NULL DEFAULT 'safe-prime'")
            columns = {row["name"] for row in connection.execute("PRAGMA table_info(conjectures)")}
            if "proof_scope" not in columns:
                connection.execute("ALTER TABLE conjectures ADD COLUMN proof_scope TEXT NOT NULL DEFAULT 'instances'")
        with self.db.transaction() as connection:
            self._seed(connection)
            self._seed_curve_campaigns(connection)

    # ------------------------------------------------------------------ setup
    def _seed(self, connection: Any) -> None:
        if connection.execute("SELECT 1 FROM rho_campaign WHERE id = 1").fetchone():
            return
        coordinator = connection.execute("SELECT id FROM contributors WHERE handle = 'coordinator'").fetchone()["id"]
        source = files("dlog_rho.solvers").joinpath("baseline_rho.py").read_text()
        now = self.now()
        experiment = connection.execute(
            """INSERT INTO rho_experiments(author_id, description, source, status, created_at, decided_at)
            VALUES (?, ?, ?, 'baseline', ?, ?)""",
            (coordinator, "Pollard rho, r-adding walk (r = 20), distinguished points (theta = 2^-8)", source, now, now),
        ).lastrowid
        connection.execute("INSERT INTO rho_campaign(id, champion_id, min_ratio, created_at) VALUES (1, ?, ?, ?)",
                           (experiment, self.min_ratio, now))

    def _seed_curve_campaigns(self, connection: Any) -> None:
        """One baseline champion per registered curve (idempotent, also for existing databases)."""
        from dlog_rho.curves import CURVES

        coordinator = connection.execute("SELECT id FROM contributors WHERE handle = 'coordinator'").fetchone()["id"]
        source = files("dlog_rho.solvers").joinpath("ec_baseline.py").read_text()
        now = self.now()
        for key, curve in CURVES.items():
            if connection.execute("SELECT 1 FROM rho_curve_campaign WHERE kind = ?", (key,)).fetchone():
                continue
            experiment = connection.execute(
                """INSERT INTO rho_experiments(author_id, kind, description, source, status, created_at, decided_at)
                VALUES (?, ?, ?, ?, 'baseline', ?, ?)""",
                (coordinator, key, f"EC r-adding walk baseline (r = 20, theta = 2^-8) on {curve.display}",
                 source, now, now),
            ).lastrowid
            connection.execute("INSERT INTO rho_curve_campaign(kind, champion_id) VALUES (?, ?)", (key, experiment))

    # ============================================================ conjectures
    def conjecture_job(self) -> dict[str, Any]:
        from dlog_discovery.pipeline import brief

        with self.db.read() as connection:
            rows = connection.execute(
                """SELECT title, status, counterexample_json FROM conjectures WHERE status != 'invalid'
                ORDER BY id DESC LIMIT 60""").fetchall()
        titles = []
        for row in rows:
            outcome = row["status"]
            cx = self.loads(row["counterexample_json"])
            if cx:
                outcome += f": at n={cx.get('n')} lhs={cx.get('lhs')} but rhs={cx.get('rhs')}"
            titles.append(f"{row['title']} [{outcome}]")
        return {"kind": "conjecture", "brief": brief(), "previous": titles[::-1], "seeds": [0, 1, 2],
                "max_llm_proof_attempts": 2}

    def submit_conjecture(self, worker: dict[str, Any], record: dict[str, Any]) -> dict[str, Any]:
        from dlog_discovery.falsify import OPS, evaluate
        from dlog_discovery.lean_gen import lake_check, lean_supported, proof_is_admissible, render, statement
        from dlog_discovery.schema import ConjectureError, validate

        claimed = str(record.get("status", ""))
        if claimed not in ("falsified", "survived", "proved", "open", "invalid"):
            raise ValueError("status must be falsified/survived/proved/open/invalid")
        raw = record.get("raw") if record.get("raw") is not None else record.get("conjecture")
        note = ""
        points = 0
        counterexample = None
        lean_stmt = proof_file = tactic = None
        axioms: list[str] = []
        try:
            conj = validate(raw)
        except ConjectureError as error:
            conj = None
            status = "invalid"
            note = f"rejected by coordinator: {error}"
        if conj is not None:
            status = claimed if claimed != "invalid" else "invalid"
            if claimed == "falsified":
                cx = record.get("counterexample") or {}
                try:
                    n = _int(cx["n"])
                    if not conj["n_range"][0] <= n <= conj["n_range"][1]:
                        raise ValueError("counterexample n outside the conjecture's range")
                    from dlog_discovery.falsify import instances
                    allowed = [(fb, rfb) for m, fb, rfb in instances(conj) if m == n]
                    pair = (cx.get("factor_base"), cx.get("rhs_factor_base"))
                    if pair not in allowed:
                        raise ValueError("counterexample instance is not one the conjecture quantifies over")
                    lhs, rhs = evaluate(conj, n, pair[0], pair[1])
                    if lhs is None or rhs is None or OPS[conj["relation"]](lhs, rhs):
                        raise ValueError(f"coordinator re-evaluation does not refute it (lhs={lhs}, rhs={rhs})")
                    counterexample = {**cx, "lhs": lhs, "rhs": rhs}
                    points = POINTS_FALSIFIED
                    note = "counterexample re-checked by the coordinator"
                except (KeyError, TypeError, ValueError) as error:
                    status = "open"
                    note = f"claimed counterexample rejected: {error}"
            elif claimed == "proved":
                tactic = str(record.get("proof_tactic") or "")
                scope = str(record.get("proof_scope") or "instances")
                if scope not in ("instances", "general"):
                    scope = "instances"
                problem = proof_is_admissible(tactic) if tactic else "no proof tactic submitted"
                from dlog_discovery.lean_gen import general_statement, render_general

                general = scope == "general"
                has_statement = (general_statement(conj) is not None) if general else (
                    lean_supported(conj) and statement(conj) is not None)
                if problem or not has_statement:
                    missing = "no general (universally quantified) Lean statement for this spec" if general \
                        else "no Lean statement for this spec"
                    status, note = "open", f"proof not accepted: {problem or missing}"
                elif not self.lean_check:
                    status, note = "survived", "proof pending: this coordinator has no Lean toolchain"
                else:
                    lean_stmt = general_statement(conj) if general else statement(conj)
                    proof_file = render_general(conj, tactic) if general else render(conj, tactic)
                    check = lake_check(proof_file, timeout=900)
                    axioms = check["axioms"]
                    if check["ok"]:
                        points = POINTS_PROVED_GENERAL if general else POINTS_PROVED
                        note = (("general (universally quantified) proof, " if general else "")
                                + ("checked by Lean and independently replayed by leanchecker" if check.get("replayed")
                                   else "lake-checked by the coordinator")
                                + (" (uses native_decide)" if check["uses_native"] else ""))
                    else:
                        status, note = "open", "coordinator lake check failed: " + check["output"][-500:]
            if conj is not None and lean_stmt is None and lean_supported(conj):
                lean_stmt = statement(conj)
        title = (conj or {}).get("title") or str((raw or {}).get("title", "unparseable conjecture") if isinstance(raw, dict) else "unparseable conjecture")[:200]
        with self.db.transaction() as connection:
            conjecture_id = connection.execute(
                """INSERT INTO conjectures(author_id, worker_id, title, statement, spec_json, status, claimed_status,
                    counterexample_json, falsification_json, lean_statement, proof_tactic, proof_file, proof_scope,
                    axioms_json, attempts_json, model, seeds_json, server_note, points, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (worker["contributor_id"], worker["id"], title, (conj or {}).get("statement", ""),
                 self.dumps(conj if conj is not None else {"raw": str(raw)[:4000]}), status, claimed,
                 self.dumps(counterexample), self.dumps(_trim(record.get("falsification") or {})), lean_stmt, tactic,
                 proof_file, "general" if (status == "proved" and str(record.get("proof_scope")) == "general")
                 else "instances",
                 self.dumps(axioms), self.dumps(_trim(record.get("proof_attempts") or [])),
                 str(record.get("model") or "")[:160], self.dumps(record.get("seeds") or []), note[:2000], points,
                 self.now()),
            ).lastrowid
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
        return {"id": conjecture_id, "status": status, "points": points, "note": note}

    def list_conjectures(self, limit: int = 100, status: str | None = None) -> dict[str, Any]:
        limit = max(1, min(limit, 500))
        query = """SELECT k.id, k.title, k.statement, k.status, k.claimed_status, k.model, k.points, k.server_note,
                    k.proof_scope, k.counterexample_json, k.axioms_json, k.seeds_json, k.created_at, c.handle
                   FROM conjectures k JOIN contributors c ON c.id = k.author_id"""
        parameters: list[Any] = []
        if status:
            query += " WHERE k.status = ?"
            parameters.append(status)
        query += " ORDER BY k.id DESC LIMIT ?"
        parameters.append(limit)
        with self.db.read() as connection:
            rows = connection.execute(query, parameters).fetchall()
            counts = {row["status"]: row["n"] for row in connection.execute(
                "SELECT status, COUNT(*) AS n FROM conjectures GROUP BY status").fetchall()}
        items = []
        for row in rows:
            item = dict(row)
            item["contributor"] = item.pop("handle")
            item["counterexample"] = self.loads(item.pop("counterexample_json"))
            item["axioms"] = self.loads(item.pop("axioms_json"))
            item["seeds"] = self.loads(item.pop("seeds_json"))
            items.append(item)
        return {"counts": counts, "total": sum(counts.values()), "conjectures": items}

    def get_conjecture(self, conjecture_id: int) -> dict[str, Any]:
        with self.db.read() as connection:
            row = connection.execute(
                """SELECT k.*, c.handle FROM conjectures k JOIN contributors c ON c.id = k.author_id
                WHERE k.id = ?""", (conjecture_id,)).fetchone()
        if row is None:
            return {}
        item = dict(row)
        item["contributor"] = item.pop("handle")
        for key in ("spec", "counterexample", "falsification", "axioms", "attempts", "seeds"):
            item[key] = self.loads(item.pop(key + "_json"))
        from dlog_discovery.latex import spec_to_latex

        item["statement_latex"] = spec_to_latex(item["spec"]) if isinstance(item["spec"], dict) else None
        return item

    # ================================================================== rho
    def rho_claim(self, worker: dict[str, Any], kinds: set[str]) -> dict[str, Any] | None:
        from dlog_rho.groups import public_cases

        with self.db.transaction() as connection:
            self._expire(connection)
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
            if "verify" in kinds:
                job = connection.execute(
                    """SELECT j.* FROM rho_jobs j JOIN rho_experiments e ON e.id = j.experiment_id
                    WHERE j.status = 'pending' AND j.kind = 'rho-verify'
                      AND (e.author_worker_id IS NULL OR e.author_worker_id != ?)
                    ORDER BY j.created_at LIMIT 1""", (worker["id"],)).fetchone()
                if job is not None:
                    return self._lease(connection, job, worker)
            if "dp" in kinds:
                task = connection.execute("SELECT * FROM rho_tasks WHERE status = 'open' ORDER BY bits, id LIMIT 1").fetchone()
                if task is not None:
                    return {"job_id": None, "kind": "dp-walk", "payload": {"task": self._task_public(task)}}
            ec_kinds = sorted(k.split("-", 1)[1] for k in kinds if k.startswith("improve-"))
            if ec_kinds:
                from dlog_rho.curves import ALIASES, CURVES

                ec_kinds = sorted({ALIASES.get(k, k) for k in ec_kinds if ALIASES.get(k, k) in CURVES})
                if not ec_kinds:
                    return None
                return self._claim_ec_improve(connection, worker, ec_kinds)
            if "ec-improve" in kinds:
                return self._claim_ec_improve(connection, worker, None)
            if "improve" not in kinds:
                return None
            job = connection.execute(
                """SELECT j.* FROM rho_jobs j JOIN rho_experiments e ON e.id = j.parent_id
                WHERE j.status = 'pending' AND j.kind = 'rho-improve' AND e.kind = 'safe-prime'
                ORDER BY j.created_at LIMIT 1"""
            ).fetchone()
            if job is None:
                champion = connection.execute(
                    "SELECT e.* FROM rho_experiments e JOIN rho_campaign c ON c.champion_id = e.id").fetchone()
                history = [dict(row) for row in connection.execute(
                    """SELECT id, description, status, ops_ratio, ci_low, ci_high, reason FROM rho_experiments
                    WHERE status != 'baseline' AND kind = 'safe-prime' ORDER BY id DESC LIMIT 12""").fetchall()]
                payload = {"suite_id": "rho-v1", "parent_experiment_id": champion["id"],
                           "parent_source": champion["source"], "parent_description": champion["description"],
                           "parent_metrics": self.loads(champion["verification_metrics_json"]).get("candidate"),
                           "public_cases": public_cases(), "research_brief": self.rho_brief(),
                           "history": history, "min_ratio": self.min_ratio}
                job_id = str(uuid.uuid4())
                connection.execute(
                    """INSERT INTO rho_jobs(id, kind, status, parent_id, payload_json, created_at)
                    VALUES (?, 'rho-improve', 'pending', ?, ?, ?)""",
                    (job_id, champion["id"], self.dumps(payload), self.now()))
                job = connection.execute("SELECT * FROM rho_jobs WHERE id = ?", (job_id,)).fetchone()
            return self._lease(connection, job, worker)

    def _claim_ec_improve(self, connection: Any, worker: dict[str, Any], kinds: list[str] | None) -> dict[str, Any] | None:
        """An improvement job against a per-curve champion (fewest experiments first)."""
        where = "" if kinds is None else f"AND c.kind IN ({','.join('?' * len(kinds))})"
        args: list[Any] = [] if kinds is None else list(kinds)
        job = connection.execute(
            f"""SELECT j.* FROM rho_jobs j JOIN rho_experiments e ON e.id = j.parent_id
            JOIN rho_curve_campaign c ON c.kind = e.kind
            WHERE j.status = 'pending' AND j.kind = 'rho-improve' {where}
            ORDER BY j.created_at LIMIT 1""", args).fetchone()
        if job is not None:
            return self._lease(connection, job, worker)
        row = connection.execute(
            f"""SELECT c.kind, c.champion_id, COUNT(e.id) AS n FROM rho_curve_campaign c
            LEFT JOIN rho_experiments e ON e.kind = c.kind
            {"WHERE c.kind IN (" + ",".join("?" * len(kinds)) + ")" if kinds else ""}
            GROUP BY c.kind ORDER BY n, c.kind LIMIT 1""", args).fetchone()
        if row is None:
            return None
        from dlog_rho.curves import get_curve

        curve = get_curve(row["kind"])
        champion = connection.execute("SELECT * FROM rho_experiments WHERE id = ?", (row["champion_id"],)).fetchone()
        history = [dict(r) for r in connection.execute(
            """SELECT id, description, status, ops_ratio, ci_low, ci_high, reason FROM rho_experiments
            WHERE status != 'baseline' AND kind = ? ORDER BY id DESC LIMIT 12""", (curve.key,)).fetchall()]
        payload = {"suite_id": f"rho-ec-{curve.key}", "curve": curve.key,
                   "parent_experiment_id": champion["id"], "parent_source": champion["source"],
                   "parent_description": champion["description"],
                   "parent_metrics": self.loads(champion["verification_metrics_json"]).get("candidate"),
                   "public_cases": curve.make_cases(f"ec-public-{curve.key}", targets=6),
                   "research_brief": self.rho_brief(curve.key), "history": history,
                   "min_ratio": self.min_ratio}
        job_id = str(uuid.uuid4())
        connection.execute(
            """INSERT INTO rho_jobs(id, kind, status, parent_id, payload_json, created_at)
            VALUES (?, 'rho-improve', 'pending', ?, ?, ?)""",
            (job_id, champion["id"], self.dumps(payload), self.now()))
        job = connection.execute("SELECT * FROM rho_jobs WHERE id = ?", (job_id,)).fetchone()
        return self._lease(connection, job, worker)

    def rho_brief(self, kind: str = "safe-prime") -> str:
        if kind != "safe-prime":
            return files("dlog_rho").joinpath("brief_ec.md").read_text()
        return files("dlog_rho").joinpath("brief.md").read_text()

    def _expire(self, connection: Any) -> None:
        for job in connection.execute(
                "SELECT * FROM rho_jobs WHERE status = 'leased' AND lease_expires < ?", (time.time(),)).fetchall():
            if job["attempts"] < 3:
                connection.execute("UPDATE rho_jobs SET status = 'pending', worker_id = NULL, lease_expires = NULL "
                                   "WHERE id = ?", (job["id"],))
            else:
                connection.execute("UPDATE rho_jobs SET status = 'failed', completed_at = ? WHERE id = ?",
                                   (self.now(), job["id"]))
                if job["kind"] == "rho-verify":
                    connection.execute("""UPDATE rho_experiments SET status = 'rejected', reason = ?, decided_at = ?
                        WHERE id = ? AND status = 'pending'""",
                                       ("verification lease expired three times", self.now(), job["experiment_id"]))

    def _lease(self, connection: Any, job: Any, worker: dict[str, Any]) -> dict[str, Any]:
        expires = time.time() + self.parent.lease_seconds
        connection.execute("UPDATE rho_jobs SET status = 'leased', worker_id = ?, lease_expires = ?, "
                           "attempts = attempts + 1 WHERE id = ?", (worker["id"], expires, job["id"]))
        return {"job_id": job["id"], "kind": job["kind"], "experiment_id": job["experiment_id"],
                "lease_expires": expires, "payload": self.loads(job["payload_json"])}

    def rho_complete(self, worker: dict[str, Any], job_id: str, result: Any) -> dict[str, Any]:
        from dlog_rho.groups import hidden_cases

        with self.db.transaction() as connection:
            job = connection.execute("SELECT * FROM rho_jobs WHERE id = ?", (job_id,)).fetchone()
            if job is None:
                raise LookupError("job not found")
            if job["status"] != "leased" or job["worker_id"] != worker["id"] or job["lease_expires"] < time.time():
                raise PermissionError("job is not leased to this worker")
            now = self.now()
            if job["kind"] == "rho-improve":
                source = result.source or ""
                if len(source.encode()) > 65536:
                    raise ValueError("source exceeds 64 KiB")
                status = "pending" if result.outcome == "completed" and source.strip() else (
                    "invalid" if source.strip() else "crashed")
                reason = "awaiting independent verification" if status == "pending" else (result.error or "failed")
                parent = connection.execute("SELECT kind, source FROM rho_experiments WHERE id = ?",
                                            (job["parent_id"],)).fetchone()
                kind = parent["kind"] if parent else "safe-prime"
                experiment_id = connection.execute(
                    """INSERT INTO rho_experiments(parent_id, author_id, author_worker_id, kind, description, source,
                        status, model, public_metrics_json, reason, created_at, decided_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (job["parent_id"], worker["contributor_id"], worker["id"], kind, result.description or "Untitled",
                     source, status, str(result.metrics.get("model", ""))[:160], self.dumps(result.metrics), reason,
                     now, None if status == "pending" else now)).lastrowid
                if status == "pending":
                    payload = self.loads(job["payload_json"])
                    if kind == "safe-prime":
                        cases = hidden_cases()
                    else:
                        from dlog_rho.curves import get_curve

                        cases = get_curve(kind).make_cases(f"ec-hidden-{kind}-{uuid.uuid4().hex[:8]}", targets=8)
                    connection.execute(
                        """INSERT INTO rho_jobs(id, kind, status, experiment_id, parent_id, payload_json, created_at)
                        VALUES (?, 'rho-verify', 'pending', ?, ?, ?, ?)""",
                        (str(uuid.uuid4()), experiment_id, job["parent_id"], self.dumps({
                            "suite_id": payload.get("suite_id", "rho-v1"), "curve": kind,
                            "parent_source": payload["parent_source"],
                            "candidate_source": source, "hidden_cases": cases, "min_ratio": self.min_ratio}),
                         now))
                response = {"experiment_id": experiment_id, "status": status}
            else:
                response = self._verify(connection, worker, job, result)
            connection.execute("""UPDATE rho_jobs SET status = 'completed', result_json = ?, completed_at = ?,
                lease_expires = NULL, experiment_id = COALESCE(experiment_id, ?) WHERE id = ?""",
                               (self.dumps(_trim(result.metrics)), now, response["experiment_id"], job["id"]))
            return response

    def _verify(self, connection: Any, worker: dict[str, Any], job: Any, result: Any) -> dict[str, Any]:
        from dlog_rho.stats import ratio_ci

        experiment = connection.execute("SELECT * FROM rho_experiments WHERE id = ?", (job["experiment_id"],)).fetchone()
        if experiment is None or experiment["status"] != "pending":
            raise PermissionError("experiment is no longer awaiting verification")
        if experiment["author_worker_id"] == worker["id"]:
            raise PermissionError("the author worker cannot verify its own experiment")
        payload = self.loads(job["payload_json"])
        is_ec = experiment["kind"] != "safe-prime"
        status, reason, ratio, low, high = "rejected", result.error or "independent verification failed", None, None, None
        if result.outcome == "completed":
            cases = result.metrics.get("cases")
            expected = [case["id"] for case in payload["hidden_cases"]]
            if not isinstance(cases, list) or [c.get("id") for c in cases] != expected:
                raise ValueError(f"verification must report all {len(expected)} hidden cases in order")
            if is_ec:
                # curve acceptance: ops per walked step (correctness is never attainable);
                # telemetry sanity: 0 < steps <= ops (a step is at least one oracle op), dps <= steps
                parent_rate, candidate_rate = [], []
                for c in cases:
                    for side in ("parent", "candidate"):
                        ops, steps, dps = float(c[f"{side}_ops"]), float(c[f"{side}_steps"]), float(c[f"{side}_dps"])
                        if not (0 < steps <= ops) or not (0 <= dps <= steps):
                            raise ValueError(f"invalid walk telemetry for case {c['id']} ({side}): "
                                             "need 0 < steps <= ops and dps <= steps")
                    parent_rate.append(float(c["parent_ops"]) / float(c["parent_steps"]))
                    candidate_rate.append(float(c["candidate_ops"]) / float(c["candidate_steps"]))
                stats = ratio_ci(parent_rate, candidate_rate)
                ratio, low, high = stats["ratio"], stats["ci_low"], stats["ci_high"]
                champion = connection.execute("SELECT champion_id FROM rho_curve_campaign WHERE kind = ?",
                                              (experiment["kind"],)).fetchone()["champion_id"]
                if champion != experiment["parent_id"]:
                    status, reason = "superseded", "the curve champion changed while this candidate awaited verification"
                elif experiment["source"] == payload["parent_source"]:
                    reason = "candidate source is identical to its parent"
                elif ratio >= self.min_ratio and low > 1.0:
                    status = "accepted"
                    reason = (f"ops per walk step {ratio:.3f}x fewer than parent "
                              f"(95% CI {low:.3f}-{high:.3f}) on {experiment['kind']}")
                else:
                    reason = (f"ops-per-step ratio {ratio:.3f} (95% CI {low:.3f}-{high:.3f}) does not meet "
                              f">= {self.min_ratio:.2f} with CI above 1")
            else:
                parent_ops = [float(c["parent_ops"]) for c in cases]
                candidate_ops = [float(c["candidate_ops"]) for c in cases]
                if min(parent_ops + candidate_ops) <= 0 or not all(map(math.isfinite, parent_ops + candidate_ops)):
                    raise ValueError("operation counts must be positive")
                correct = sum(1 for c in cases if c.get("correct") is True)
                stats = ratio_ci(parent_ops, candidate_ops)
                ratio, low, high = stats["ratio"], stats["ci_low"], stats["ci_high"]
                champion = connection.execute("SELECT champion_id FROM rho_campaign WHERE id = 1").fetchone()["champion_id"]
                if correct != len(cases):
                    reason = f"hidden verification passed {correct}/{len(cases)} cases"
                elif champion != experiment["parent_id"]:
                    status, reason = "superseded", "the rho champion changed while this candidate awaited verification"
                elif experiment["source"] == payload["parent_source"]:
                    reason = "candidate source is identical to its parent"
                elif ratio >= self.min_ratio and low > 1.0:
                    status = "accepted"
                    reason = f"mean group operations {ratio:.3f}x fewer than parent (95% CI {low:.3f}-{high:.3f})"
                else:
                    reason = (f"ops ratio {ratio:.3f} (95% CI {low:.3f}-{high:.3f}) does not meet "
                              f">= {self.min_ratio:.2f} with CI above 1")
        connection.execute(
            """UPDATE rho_experiments SET status = ?, verifier_worker_id = ?, verification_metrics_json = ?,
            ops_ratio = ?, ci_low = ?, ci_high = ?, reason = ?, decided_at = ? WHERE id = ?""",
            (status, worker["id"], self.dumps(_trim(result.metrics)), ratio, low, high, reason, self.now(),
             experiment["id"]))
        if status == "accepted":
            if is_ec:
                connection.execute("UPDATE rho_curve_campaign SET champion_id = ? WHERE kind = ?",
                                   (experiment["id"], experiment["kind"]))
            else:
                connection.execute("UPDATE rho_campaign SET champion_id = ? WHERE id = 1", (experiment["id"],))
        return {"experiment_id": experiment["id"], "status": status, "ops_ratio": ratio, "ci95": [low, high]}

    # --------------------------------------------------------- DP tasks
    def create_task(self, bits: int | None, r: int = 32, theta_bits: int | None = None,
                    seed: int | None = None, kind: str = "safe-prime") -> dict:
        from dlog_rho.groups import make_case

        rng = random.Random(seed if seed is not None else secrets.randbits(64))
        if kind != "safe-prime":
            from dlog_rho.curves import get_curve

            curve = get_curve(kind)  # raises ValueError for unknown curves
            kind = curve.key  # aliases (secp256r1, nistp384, ...) store canonically
            bits = curve.N.bit_length()
            case = curve.make_case(f"task-{kind}", rng)
            # a Python walker does ~6k curve steps/s, so a fine threshold keeps pooled
            # statistics flowing: one distinguished point per ~2^16 steps (~11 s per walker)
            theta = theta_bits if theta_bits is not None else 16
            stored = ("0", str(curve.N), str(case["g"]), str(case["h"]))
        else:
            if bits is None or not 32 <= bits <= 96:
                raise ValueError("distributed tasks use 32..96-bit groups")
            case = make_case(f"task-{bits}", bits, rng)
            # about 2^20 distinguished points per task, whatever its size: GPU walkers cover 2^34 steps a
            # second, so a finer threshold would flood the coordinator with points to verify and store
            theta = theta_bits if theta_bits is not None else min(28, max(4, bits // 4 - 2, bits // 2 - 20))
            stored = (str(case["p"]), str(case["q"]), str(case["g"]), str(case["h"]))
        with self.db.transaction() as connection:
            task_id = connection.execute(
                """INSERT INTO rho_tasks(kind, bits, p, q, g, h, r, theta_bits, walk_seed, status, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'open', ?)""",
                (kind, bits, *stored, r, theta, str(rng.getrandbits(63)), self.now())).lastrowid
            task = connection.execute("SELECT * FROM rho_tasks WHERE id = ?", (task_id,)).fetchone()
        return self._task_public(task)

    def _task_public(self, row: Any) -> dict[str, Any]:
        from dlog_rho.curves import CURVES

        item = dict(row)
        out = {key: item[key] for key in ("id", "kind", "bits", "p", "q", "g", "h", "r", "theta_bits", "walk_seed",
                                          "status", "solution", "points_count", "steps_total", "collisions",
                                          "created_at", "solved_at")}
        out["display"] = CURVES[item["kind"]].display if item["kind"] in CURVES else None
        return out

    STEP_WINDOW = 60.0

    def _log_steps(self, steps: int, worker_id: str = "") -> None:
        now = time.time()
        with self._lock_power():
            if steps:
                self._step_log.append((now, steps, worker_id))
            while self._step_log and now - self._step_log[0][0] > self.STEP_WINDOW:
                self._step_log.popleft()

    def _lock_power(self):
        return self._power_lock

    def steps_per_second(self) -> float:
        """Average pooled-rho speed of everyone over the last minute."""
        self._log_steps(0)
        with self._lock_power():
            return sum(entry[1] for entry in self._step_log) / self.STEP_WINDOW

    def active_walkers(self) -> int:
        """Devices that submitted walk steps in the last minute."""
        self._log_steps(0)
        with self._lock_power():
            return len({entry[2] for entry in self._step_log})

    def submit_points(self, worker: dict[str, Any], task_id: int, points: list, steps: int) -> dict[str, Any]:
        if len(points) > 5000:
            raise ValueError("at most 5000 points per submission")
        with self.db.transaction() as connection:
            task = connection.execute("SELECT * FROM rho_tasks WHERE id = ?", (task_id,)).fetchone()
            if task is None:
                raise LookupError("task not found")
            if task["status"] != "open":
                return {"accepted": 0, "rejected": 0, "solved": True, "solution": task["solution"], "collision": False}
            q = int(task["q"])
            mask = (1 << task["theta_bits"]) - 1
            if task["kind"] != "safe-prime":
                from dlog_rho.curves import get_curve

                curve = get_curve(task["kind"])
                h_enc = int(task["h"])

                def cheap_ok(x: int) -> bool:
                    if not 0 < x < 2 * curve.P or x & mask:
                        return False
                    try:
                        curve.decode(x)
                    except ValueError:
                        return False
                    return True

                def full_ok(x: int, a: int, b: int) -> bool:
                    return curve.verify_point(x, a, b, h_enc)

                def sampled(x: int) -> bool:
                    # full curve verification costs ~10^5x a safe-prime one, so only a
                    # deterministic ~1/32 sample is checked up front; collisions always are
                    return int.from_bytes(hashlib.sha256(str(x).encode()).digest()[:2], "big") % 32 == 0
            else:
                p, g, h = int(task["p"]), int(task["g"]), int(task["h"])

                def cheap_ok(x: int) -> bool:
                    return 0 < x < p and not x & mask

                def full_ok(x: int, a: int, b: int) -> bool:
                    return pow(g, a, p) * pow(h, b, p) % p == x

                def sampled(x: int) -> bool:
                    return True
            accepted = rejected = duplicates = 0
            solution = None
            for entry in points:
                try:
                    x, a, b = (_int(v) for v in entry)
                except (TypeError, ValueError):
                    rejected += 1
                    continue
                a %= q
                b %= q
                if not cheap_ok(x) or (sampled(x) and not full_ok(x, a, b)):
                    rejected += 1
                    continue
                previous = connection.execute("SELECT a, b, worker_id FROM rho_points WHERE task_id = ? AND x = ?",
                                              (task_id, str(x))).fetchone()
                if previous is None:
                    connection.execute("INSERT INTO rho_points(task_id, x, a, b, worker_id, created_at) "
                                       "VALUES (?, ?, ?, ?, ?, ?)", (task_id, str(x), str(a), str(b), worker["id"],
                                                                     self.now()))
                    accepted += 1
                    continue
                a2, b2 = int(previous["a"]), int(previous["b"])
                if (b - b2) % q == 0:
                    duplicates += 1  # same walk reached again (or useless collision)
                    continue
                # a collision decides the task, so both sides are fully verified first;
                # an invalid stored point is replaced by the genuine one
                if not full_ok(x, a, b):
                    rejected += 1
                    continue
                if not full_ok(x, a2, b2):
                    connection.execute("UPDATE rho_points SET a = ?, b = ?, worker_id = ?, created_at = ? "
                                       "WHERE task_id = ? AND x = ?",
                                       (str(a), str(b), worker["id"], self.now(), task_id, str(x)))
                    accepted += 1
                    continue
                connection.execute("UPDATE rho_tasks SET collisions = collisions + 1 WHERE id = ?", (task_id,))
                candidate = (a2 - a) * pow(b - b2, -1, q) % q
                if task["kind"] != "safe-prime":
                    from dlog_rho.curves import get_curve

                    curve = get_curve(task["kind"])
                    if curve.encode(curve.mul_scalar(candidate)) == h_enc:
                        solution = candidate
                        break
                elif pow(int(task["g"]), candidate, int(task["p"])) == int(task["h"]):
                    solution = candidate
                    break
            connection.execute("""INSERT INTO rho_contributions(task_id, worker_id, points, steps) VALUES (?, ?, ?, ?)
                ON CONFLICT(task_id, worker_id) DO UPDATE SET points = points + excluded.points,
                steps = steps + excluded.steps""", (task_id, worker["id"], accepted, max(0, int(steps))))
            connection.execute("UPDATE rho_tasks SET points_count = points_count + ?, steps_total = steps_total + ? "
                               "WHERE id = ?", (accepted, max(0, int(steps)), task_id))
            if solution is not None:
                connection.execute("""UPDATE rho_tasks SET status = 'solved', solution = ?, solved_by = ?, solved_at = ?
                    WHERE id = ?""", (str(solution), worker["id"], self.now(), task_id))
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
        # the home page's live steps/s: claimed steps, capped at what the submitted points make plausible
        plausible = (len(points) + 1) * 8 << int(task["theta_bits"])
        self._log_steps(min(max(0, int(steps)), plausible) if accepted or duplicates else 0, worker["id"])
        next_task = self.queue_next_task(task["bits"]) if solution is not None else None
        return {"accepted": accepted, "rejected": rejected, "duplicates": duplicates,
                "next_task": next_task["id"] if next_task else None,
                "solved": solution is not None, "solution": None if solution is None else str(solution),
                "collision": solution is not None}

    def submit_rho_idea(self, worker: dict[str, Any], source: str, description: str, model: str,
                        kind: str = "safe-prime") -> dict[str, Any]:
        """A rho solver proposed directly (e.g. by an AI over MCP): statically checked here, then measured
        against the champion by an independent worker on hidden cases, exactly like worker proposals.
        kind selects the campaign: 'safe-prime' or a registered curve key."""
        from dlog_rho.groups import hidden_cases
        from dlog_rho.policy import check_generic_source

        if len(source.encode()) > 65536:
            raise ValueError("source exceeds 64 KiB")
        problems = check_generic_source(source)
        if problems:
            raise ValueError("source violates the generic-group policy: " + "; ".join(problems[:5]))
        now = self.now()
        with self.db.transaction() as connection:
            if kind == "safe-prime":
                champion = connection.execute(
                    "SELECT e.* FROM rho_experiments e JOIN rho_campaign c ON c.champion_id = e.id").fetchone()
                cases = hidden_cases()
            else:
                from dlog_rho.curves import get_curve

                curve = get_curve(kind)
                kind = curve.key
                champion = connection.execute(
                    """SELECT e.* FROM rho_experiments e JOIN rho_curve_campaign c ON c.champion_id = e.id
                    WHERE c.kind = ?""", (kind,)).fetchone()
                cases = curve.make_cases(f"ec-hidden-{kind}-{uuid.uuid4().hex[:8]}", targets=8)
            pending = connection.execute(
                "SELECT COUNT(*) FROM rho_experiments WHERE author_id = ? AND status = 'pending'",
                (worker["contributor_id"],)).fetchone()[0]
            if pending >= 3:
                raise PermissionError("you already have 3 ideas waiting for verification; wait for their verdicts")
            experiment_id = connection.execute(
                """INSERT INTO rho_experiments(parent_id, author_id, author_worker_id, kind, description, source,
                    status, model, public_metrics_json, reason, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, '{}', 'awaiting independent verification', ?)""",
                (champion["id"], worker["contributor_id"], worker["id"], kind, (description or "Untitled")[:500],
                 source, model[:160], now)).lastrowid
            connection.execute(
                """INSERT INTO rho_jobs(id, kind, status, experiment_id, parent_id, payload_json, created_at)
                VALUES (?, 'rho-verify', 'pending', ?, ?, ?, ?)""",
                (str(uuid.uuid4()), experiment_id, champion["id"], self.dumps({
                    "suite_id": "rho-v1" if kind == "safe-prime" else f"rho-ec-{kind}", "curve": kind,
                    "parent_source": champion["source"], "candidate_source": source,
                    "hidden_cases": cases, "min_ratio": self.min_ratio}), now))
        return {"experiment_id": experiment_id, "status": "pending", "parent_id": champion["id"], "kind": kind}

    def _setting(self, name: str, default: Any) -> Any:
        admin = getattr(self.parent, "admin", None)
        return admin.setting(name) if admin else default

    def walk_table(self, task_id: int) -> dict[str, Any]:
        """The shared r-adding step table of a task, so clients that cannot reproduce Python's
        random generator (browsers) walk the same iteration function as everyone else."""
        from dlog_rho.distributed import ec_step_table, step_table

        cached = self._walk_cache.get(task_id)
        if cached is not None:
            return cached
        with self.db.read() as connection:
            row = connection.execute("SELECT * FROM rho_tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise LookupError("task not found")
        task = dict(row)
        steps_a, steps_b, table = ec_step_table(task) if task["kind"] != "safe-prime" else step_table(task)
        out = {"task_id": task_id, "kind": task["kind"], "r": task["r"], "theta_bits": task["theta_bits"],
               "steps_a": [str(v) for v in steps_a], "steps_b": [str(v) for v in steps_b],
               "table": [str(v) for v in table]}
        self._walk_cache[task_id] = out
        return out

    def evaluate_conjecture(self, worker: dict[str, Any], raw: Any, model: str = "human (browser)") -> dict[str, Any]:
        """Run the falsify → Lean pipeline on the coordinator for a hand-written conjecture
        (browser contributors have neither Python nor Lean), then store it like any submission."""
        from dlog_discovery.pipeline import run_conjecture

        handle = worker.get("contributor") or worker.get("handle") or worker.get("contributor_id")
        now = time.monotonic()
        recent = [t for t in self._evaluations.get(handle, []) if now - t < 3600]
        limit = self._setting("evaluations_per_hour", EVALUATIONS_PER_HOUR)
        if len(recent) >= limit:
            raise PermissionError(f"limit of {limit} hand-written conjectures per hour reached; try again later")
        self._evaluations[handle] = recent + [now]
        if not self._evaluating.acquire(blocking=False):
            raise PermissionError("the coordinator is evaluating another conjecture; try again in a moment")
        try:
            record = run_conjecture(raw, None, falsify_budget=60.0)
        finally:
            self._evaluating.release()
        tactic = None
        if record["status"] == "proved":
            tactic = next(a["tactic"] for a in reversed(record["proof_attempts"]) if a["ok"])
        submission = {"status": record["status"], "raw": raw, "conjecture": record.get("conjecture"),
                      "counterexample": record.get("counterexample"),
                      "falsification": record.get("falsification", {}), "proof_tactic": tactic,
                      "proof_attempts": record.get("proof_attempts", []), "model": model[:160] or "human (browser)",
                      "seeds": record.get("seeds", [])}
        if record["status"] == "invalid":
            return {"id": None, "status": "invalid", "points": 0, "note": record.get("error", "invalid conjecture")}
        return self.submit_conjecture(worker, submission)

    def _task_view(self, connection: Any, row: Any, top: int = 10) -> dict[str, Any]:
        """Public task with its top contributors and a progress estimate from verified points only."""
        item = self._task_public(row)
        solver = connection.execute("SELECT name FROM workers WHERE id = ?", (row["solved_by"],)).fetchone() if row["solved_by"] else None
        item["solved_by"] = solver["name"] if solver else None
        item["contributors_count"] = connection.execute(
            "SELECT COUNT(*) FROM rho_contributions WHERE task_id = ?", (row["id"],)).fetchone()[0]
        item["contributors"] = self._task_contributors(connection, row["id"], top, 0)
        item["expected_steps"] = round(math.sqrt(math.pi * int(row["q"]) / 2))
        # each verified distinguished point stands for ~2^θ steps; reported step counts are unverified
        item["steps_estimate"] = int(row["points_count"]) << int(row["theta_bits"])
        return item

    @staticmethod
    def _task_contributors(connection: Any, task_id: int, limit: int, offset: int) -> list[dict[str, Any]]:
        rows = connection.execute(
            """SELECT w.name, c.handle, rc.points, rc.steps FROM rho_contributions rc
            JOIN workers w ON w.id = rc.worker_id JOIN contributors c ON c.id = w.contributor_id
            WHERE rc.task_id = ? ORDER BY rc.points DESC, w.name LIMIT ? OFFSET ?""", (task_id, limit, offset)).fetchall()
        return [{"worker": r["name"], "contributor": r["handle"], "points": r["points"], "steps": r["steps"]} for r in rows]

    def list_tasks(self, status: str | None = None, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        return self.tasks_page(status, limit, offset)["tasks"]

    def tasks_page(self, status: str | None = None, limit: int = 20, offset: int = 0) -> dict[str, Any]:
        """Open tasks come first (smallest first, the one everyone works on); solved ones newest first."""
        limit, offset = max(1, min(int(limit), 100)), max(0, int(offset))
        where, args = ("WHERE status = ?", [status]) if status in ("open", "solved") else ("", [])
        order = "ORDER BY status = 'solved', CASE WHEN status = 'open' THEN bits END, COALESCE(solved_at, created_at) DESC, id DESC"
        with self.db.read() as connection:
            total = connection.execute(f"SELECT COUNT(*) FROM rho_tasks {where}", args).fetchone()[0]
            rows = connection.execute(f"SELECT * FROM rho_tasks {where} {order} LIMIT ? OFFSET ?", [*args, limit, offset]).fetchall()
            tasks = [self._task_view(connection, row) for row in rows]
        return {"total": total, "offset": offset, "limit": limit, "tasks": tasks}

    def task_detail(self, task_id: int, limit: int = 25, offset: int = 0) -> dict[str, Any]:
        limit, offset = max(1, min(int(limit), 200)), max(0, int(offset))
        with self.db.read() as connection:
            row = connection.execute("SELECT * FROM rho_tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                raise LookupError("task not found")
            item = self._task_view(connection, row, top=0)
            item["contributors"] = self._task_contributors(connection, task_id, limit, offset)
        item["contributors_offset"], item["contributors_limit"] = offset, limit
        return item

    def dashboard_tasks(self) -> list[dict[str, Any]]:
        """What the pages poll every few seconds: every open task plus the five most recently solved."""
        return self.tasks_page("open", 100)["tasks"] + self.tasks_page("solved", 5)["tasks"]

    def max_solved_bits(self) -> int:
        with self.db.read() as connection:
            return connection.execute("SELECT COALESCE(MAX(bits), 0) FROM rho_tasks WHERE status = 'solved'").fetchone()[0]

    def queue_next_task(self, solved_bits: int) -> dict[str, Any] | None:
        """Keep one task open: after a solve, open the next size on the ladder (DLOG_TASK_LADDER)."""
        if os.getenv("DLOG_AUTO_TASKS", "1") == "0" or not self._setting("auto_tasks", True):
            return None
        with self.db.read() as connection:
            if connection.execute("SELECT 1 FROM rho_tasks WHERE status = 'open' LIMIT 1").fetchone():
                return None
        ladder_text = os.getenv("DLOG_TASK_LADDER") or self._setting("task_ladder", "64,72,80,88,96")
        ladder = sorted(int(b) for b in ladder_text.split(",") if b.strip())
        bits = next((b for b in ladder if b > solved_bits), ladder[-1])
        return self.create_task(bits)

    def rho_summary(self) -> dict[str, Any]:
        with self.db.read() as connection:
            campaign = connection.execute("SELECT * FROM rho_campaign WHERE id = 1").fetchone()
            curve_campaigns = [dict(row) for row in connection.execute(
                """SELECT c.kind, c.champion_id, e.description, e.ops_ratio, e.ci_low, e.ci_high
                FROM rho_curve_campaign c JOIN rho_experiments e ON e.id = c.champion_id ORDER BY c.kind""")]
            rows = connection.execute(
                """SELECT e.id, e.parent_id, e.kind, e.description, e.status, e.model, e.ops_ratio, e.ci_low,
                    e.ci_high, e.reason, e.created_at, e.decided_at, e.public_metrics_json,
                    e.verification_metrics_json, c.handle
                FROM rho_experiments e JOIN contributors c ON c.id = e.author_id ORDER BY e.id DESC LIMIT 100"""
            ).fetchall()
        experiments = []
        for row in rows:
            item = dict(row)
            item["contributor"] = item.pop("handle")
            public = self.loads(item.pop("public_metrics_json"))
            verification = self.loads(item.pop("verification_metrics_json"))
            item["public"] = {k: public.get(k) for k in ("suite_id", "metric", "ops_ratio", "ops_ratio_ci95",
                                                         "candidate", "parent")} if public else {}
            item["verification"] = {k: verification.get(k) for k in ("suite_id", "metric", "ops_ratio",
                                                                     "ops_ratio_ci95", "candidate", "parent",
                                                                     "correct", "total")} if verification else {}
            experiments.append(item)
        return {"suite_id": "rho-v1", "metric": "mean group operations to solve (95% CI)",
                "champion_id": campaign["champion_id"], "min_ratio": campaign["min_ratio"],
                "curve_campaigns": curve_campaigns,
                "experiments": experiments, "tasks": self.dashboard_tasks()}

    def get_rho_experiment(self, experiment_id: int) -> dict[str, Any]:
        with self.db.read() as connection:
            row = connection.execute("""SELECT e.*, c.handle FROM rho_experiments e JOIN contributors c
                ON c.id = e.author_id WHERE e.id = ?""", (experiment_id,)).fetchone()
        if row is None:
            return {}
        item = dict(row)
        item["contributor"] = item.pop("handle")
        item["public_metrics"] = self.loads(item.pop("public_metrics_json"))
        item["verification_metrics"] = self.loads(item.pop("verification_metrics_json"))
        return item

    # ------------------------------------------------------------ points
    def extra_points(self) -> dict[str, dict[str, int]]:
        """Per-contributor points from the new tracks (only proved/falsified conjectures earn any)."""
        out: dict[str, dict[str, int]] = {}

        def bucket(handle: str) -> dict[str, int]:
            return out.setdefault(handle, {"points": 0, "proved": 0, "falsified": 0, "rho_accepted": 0,
                                           "rho_verified": 0, "rho_verifications": 0, "dp_points": 0,
                                           "dp_collisions": 0})

        with self.db.read() as connection:
            for row in connection.execute(
                    """SELECT c.handle, k.status, COUNT(*) AS n, SUM(k.points) AS pts FROM conjectures k
                    JOIN contributors c ON c.id = k.author_id WHERE k.status IN ('proved', 'falsified')
                    GROUP BY c.handle, k.status"""):
                b = bucket(row["handle"])
                b[row["status"]] += row["n"]
                b["points"] += row["pts"] or 0
            for row in connection.execute(
                    """SELECT c.handle, e.status, COUNT(*) AS n FROM rho_experiments e
                    JOIN contributors c ON c.id = e.author_id WHERE e.status IN ('accepted', 'rejected', 'superseded')
                    GROUP BY c.handle, e.status"""):
                b = bucket(row["handle"])
                b["rho_verified"] += row["n"]
                b["points"] += row["n"] * POINTS_RHO_VERIFIED_EXPERIMENT
                if row["status"] == "accepted":
                    b["rho_accepted"] += row["n"]
                    b["points"] += row["n"] * POINTS_RHO_ACCEPTED
            for row in connection.execute(
                    """SELECT c.handle, COUNT(*) AS n FROM rho_jobs j JOIN workers w ON w.id = j.worker_id
                    JOIN contributors c ON c.id = w.contributor_id
                    WHERE j.kind = 'rho-verify' AND j.status = 'completed' GROUP BY c.handle"""):
                b = bucket(row["handle"])
                b["rho_verifications"] += row["n"]
                b["points"] += row["n"] * POINTS_RHO_VERIFICATION
            for row in connection.execute(
                    """SELECT c.handle, SUM(rc.points) AS n FROM rho_contributions rc JOIN workers w ON w.id = rc.worker_id
                    JOIN contributors c ON c.id = w.contributor_id GROUP BY c.handle"""):
                b = bucket(row["handle"])
                b["dp_points"] += row["n"] or 0
                b["points"] += (row["n"] or 0) // DP_POINTS_PER_CREDIT
            for row in connection.execute(
                    """SELECT c.handle, COUNT(*) AS n FROM rho_tasks t JOIN workers w ON w.id = t.solved_by
                    JOIN contributors c ON c.id = w.contributor_id GROUP BY c.handle"""):
                b = bucket(row["handle"])
                b["dp_collisions"] += row["n"]
                b["points"] += row["n"] * POINTS_DP_COLLISION
        return out


def _trim(value: Any, limit: int = 60000) -> Any:
    """Keep stored worker-supplied JSON bounded."""
    import json

    text = json.dumps(value, default=str)
    if len(text) <= limit:
        return json.loads(text)
    return {"truncated": True, "preview": text[:limit]}
