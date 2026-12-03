from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import time
import uuid
from datetime import datetime, timezone
from importlib.resources import files
from pathlib import Path
from typing import Any

from .benchmarks import SUITE_ID, make_cases, public_cases
from .db import Database
from .schemas import JobResult, ResearchNoteSubmission, WorkerRegistration


class ServiceError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def dumps(value: Any) -> str:
    try:
        return json.dumps(value, separators=(",", ":"), allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ServiceError(422, f"invalid JSON values: {error}") from error


def loads(value: str) -> Any:
    return json.loads(value)


def experiment_dict(row: Any, include_source: bool = False) -> dict[str, Any]:
    item = dict(row)
    item["public_metrics"] = loads(item.pop("public_metrics_json"))
    item["verification_metrics"] = loads(item.pop("verification_metrics_json"))
    if "handle" in item:
        item["contributor"] = item.pop("handle")
    if not include_source:
        item.pop("source", None)
    return item


class ResearchService:
    def __init__(
        self,
        database_path: str,
        registration_key: str | None = None,
        min_speedup: float = 1.03,
        lease_seconds: int = 900,
        program_path: str = str(Path(__file__).with_name("program.md")),
        lean_check: bool | None = None,
    ):
        if not math.isfinite(min_speedup) or min_speedup <= 0:
            raise ValueError("min_speedup must be a positive finite number")
        self.db = Database(database_path)
        self.registration_key = registration_key
        self.min_speedup = min_speedup
        self.lease_seconds = lease_seconds
        self.program_path = Path(program_path)
        self._seed()
        from .tracks import TrackService

        self.tracks = TrackService(self, min_ratio=min_speedup, lean_check=lean_check)

    def close(self) -> None:
        self.db.close()

    def _seed(self) -> None:
        with self.db.transaction() as connection:
            if connection.execute("SELECT 1 FROM campaigns WHERE id = 1").fetchone():
                return
            now = utc_now()
            contributor = connection.execute(
                "INSERT INTO contributors(handle, created_at) VALUES (?, ?)",
                ("coordinator", now),
            ).lastrowid
            source = files("dlog_research").joinpath("default_solver.py").read_text()
            experiment = connection.execute(
                """INSERT INTO experiments(
                    parent_id, author_id, description, source, status, speedup, created_at, decided_at
                ) VALUES (NULL, ?, ?, ?, 'baseline', 1.0, ?, ?)""",
                (contributor, "Baby-step giant-step baseline", source, now, now),
            ).lastrowid
            connection.execute(
                "INSERT INTO campaigns(id, suite_id, champion_id, min_speedup, created_at) VALUES (1, ?, ?, ?, ?)",
                (SUITE_ID, experiment, self.min_speedup, now),
            )

    def register_worker(self, registration: WorkerRegistration) -> dict[str, Any]:
        if self.registration_key and registration.registration_key != self.registration_key:
            raise ServiceError(403, "invalid registration key")
        if len(dumps(registration.capabilities).encode()) > 4096:
            raise ServiceError(413, "capabilities exceed 4 KiB")
        token = "dlw_" + secrets.token_urlsafe(32)
        worker_id = str(uuid.uuid4())
        now = utc_now()
        with self.db.transaction() as connection:
            connection.execute(
                "INSERT INTO contributors(handle, created_at) VALUES (?, ?) ON CONFLICT(handle) DO NOTHING",
                (registration.contributor, now),
            )
            contributor = connection.execute(
                "SELECT id FROM contributors WHERE handle = ?", (registration.contributor,)
            ).fetchone()["id"]
            connection.execute(
                """INSERT INTO workers(
                    id, name, token_hash, contributor_id, capabilities_json, created_at, last_seen
                ) VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (
                    worker_id,
                    registration.name,
                    token_hash(token),
                    contributor,
                    dumps(registration.capabilities),
                    now,
                    time.time(),
                ),
            )
        return {"worker_id": worker_id, "token": token, "contributor": registration.contributor}

    def authenticate(self, token: str) -> dict[str, Any]:
        with self.db.read() as connection:
            row = connection.execute(
                """SELECT w.id, w.name, w.contributor_id, c.handle, w.last_seen
                FROM workers w JOIN contributors c ON c.id = w.contributor_id
                WHERE w.token_hash = ?""",
                (token_hash(token),),
            ).fetchone()
        if row is None:
            raise ServiceError(401, "invalid worker token")
        worker = dict(row)
        seen = worker.pop("last_seen")
        if time.time() - seen > 30:  # presence for the leaderboard's live indicator
            with self.db.transaction() as connection:
                connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
        return worker

    def update_profile(self, worker: dict[str, Any], profile: dict[str, Any]) -> dict[str, Any]:
        """Self-reported hardware/model description shown on profiles (display only; never scored)."""
        allowed = {key: profile[key] for key in ("hardware", "llm_meta", "device") if key in profile}
        if "llm" in profile:  # the model a browser runs in the tab (credited on the leaderboard)
            if not isinstance(profile["llm"], str) or not 1 <= len(profile["llm"].strip()) <= 120:
                raise ServiceError(422, "llm must be a model name of 1-120 characters")
            allowed["llm"] = profile["llm"].strip()
        if "throughput" in profile:  # live tokens/s of the worker's model, measured by the worker
            raw = profile["throughput"] if isinstance(profile["throughput"], dict) else {}
            try:
                rate = float(raw.get("tokens_per_s"))
            except (TypeError, ValueError):
                raise ServiceError(422, "throughput.tokens_per_s must be a number") from None
            if not 0 < rate < 100_000:
                raise ServiceError(422, "throughput.tokens_per_s out of range")
            allowed["throughput"] = {"tokens_per_s": round(rate, 1), "at": time.time()}
        if len(dumps(allowed).encode()) > 4096:
            raise ServiceError(413, "profile exceeds 4 KiB")
        with self.db.transaction() as connection:
            row = connection.execute("SELECT capabilities_json FROM workers WHERE id = ?", (worker["id"],)).fetchone()
            caps = loads(row["capabilities_json"] or "{}") if row else {}
            caps.update(allowed)
            caps["profile_updated"] = utc_now()
            connection.execute("UPDATE workers SET capabilities_json = ?, last_seen = ? WHERE id = ?",
                               (dumps(caps), time.time(), worker["id"]))
        return {"ok": True}

    def heartbeat(self, worker: dict[str, Any]) -> dict[str, Any]:
        with self.db.transaction() as connection:
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
        return {"ok": True, "server_time": utc_now()}

    def _expire_jobs(self, connection: Any) -> None:
        expired = connection.execute(
            "SELECT * FROM jobs WHERE status = 'leased' AND lease_expires < ?", (time.time(),)
        ).fetchall()
        for job in expired:
            if job["attempts"] < 3:
                connection.execute(
                    "UPDATE jobs SET status = 'pending', worker_id = NULL, lease_expires = NULL WHERE id = ?",
                    (job["id"],),
                )
                continue
            connection.execute(
                "UPDATE jobs SET status = 'failed', completed_at = ? WHERE id = ?", (utc_now(), job["id"])
            )
            if job["kind"] == "verify" and job["experiment_id"]:
                connection.execute(
                    """UPDATE experiments SET status = 'rejected', reason = ?,
                    decided_at = ? WHERE id = ? AND status = 'pending'""",
                    ("verification lease expired three times", utc_now(), job["experiment_id"]),
                )

    def claim_job(self, worker: dict[str, Any]) -> dict[str, Any] | None:
        with self.db.transaction() as connection:
            self._expire_jobs(connection)
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
            verification = connection.execute(
                """SELECT j.* FROM jobs j
                JOIN experiments e ON e.id = j.experiment_id
                WHERE j.status = 'pending' AND j.kind = 'verify'
                  AND (e.author_worker_id IS NULL OR e.author_worker_id != ?)
                ORDER BY j.created_at LIMIT 1""",
                (worker["id"],),
            ).fetchone()
            if verification is not None:
                return self._lease(connection, verification, worker)

            pending_improvement = connection.execute(
                "SELECT * FROM jobs WHERE status = 'pending' AND kind = 'improve' ORDER BY created_at LIMIT 1"
            ).fetchone()
            if pending_improvement is not None:
                return self._lease(connection, pending_improvement, worker)

            champion = connection.execute(
                "SELECT e.* FROM experiments e JOIN campaigns c ON c.champion_id = e.id WHERE c.id = 1"
            ).fetchone()
            job_id = str(uuid.uuid4())
            payload = {
                "suite_id": SUITE_ID,
                "parent_experiment_id": champion["id"],
                "parent_description": champion["description"],
                "parent_source": champion["source"],
                "public_cases": public_cases(),
                "research_brief": self.research_brief(),
                "min_speedup": self.min_speedup,
            }
            connection.execute(
                """INSERT INTO jobs(id, kind, status, parent_id, payload_json, created_at)
                VALUES (?, 'improve', 'pending', ?, ?, ?)""",
                (job_id, champion["id"], dumps(payload), utc_now()),
            )
            job = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            return self._lease(connection, job, worker)

    def _lease(self, connection: Any, job: Any, worker: dict[str, Any]) -> dict[str, Any]:
        lease_expires = time.time() + self.lease_seconds
        connection.execute(
            """UPDATE jobs SET status = 'leased', worker_id = ?, lease_expires = ?,
            attempts = attempts + 1 WHERE id = ?""",
            (worker["id"], lease_expires, job["id"]),
        )
        payload = loads(job["payload_json"])
        return {
            "job_id": job["id"],
            "kind": job["kind"],
            "experiment_id": job["experiment_id"],
            "lease_expires": lease_expires,
            "payload": payload,
        }

    def complete_job(self, worker: dict[str, Any], job_id: str, result: JobResult) -> dict[str, Any]:
        with self.db.transaction() as connection:
            job = connection.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
            if job is None:
                raise ServiceError(404, "job not found")
            if job["status"] != "leased" or job["worker_id"] != worker["id"]:
                raise ServiceError(409, "job is not leased to this worker")
            if job["lease_expires"] < time.time():
                raise ServiceError(409, "job lease expired; claim it again")
            if job["kind"] == "improve":
                response = self._complete_improvement(connection, worker, job, result)
            else:
                response = self._complete_verification(connection, worker, job, result)
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
            return response

    def _finish_job(self, connection: Any, job: Any, result: JobResult, experiment_id: int | None) -> None:
        connection.execute(
            """UPDATE jobs SET status = 'completed', experiment_id = ?, result_json = ?,
            completed_at = ?, lease_expires = NULL WHERE id = ?""",
            (experiment_id, dumps(result.metrics), utc_now(), job["id"]),
        )

    def _complete_improvement(
        self, connection: Any, worker: dict[str, Any], job: Any, result: JobResult
    ) -> dict[str, Any]:
        source = result.source or ""
        if len(source.encode()) > 65536:
            raise ServiceError(413, "solver source exceeds 65,536 bytes")
        if result.outcome == "completed":
            if not source.strip():
                raise ServiceError(422, "completed improvement requires solver source")
            try:
                compile(source, "solver.py", "exec")
            except SyntaxError as error:
                raise ServiceError(422, f"solver has invalid Python syntax: {error}") from error
            status = "pending"
            reason = "awaiting independent verification"
        else:
            status = "crashed" if not source.strip() else "invalid"
            reason = result.error or "local evaluation failed"
        now = utc_now()
        experiment_id = connection.execute(
            """INSERT INTO experiments(
                parent_id, author_id, author_worker_id, description, source, status,
                public_metrics_json, reason, created_at, decided_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                job["parent_id"],
                worker["contributor_id"],
                worker["id"],
                result.description or "Untitled experiment",
                source,
                status,
                dumps(result.metrics),
                reason,
                now,
                now if status != "pending" else None,
            ),
        ).lastrowid
        if status == "pending":
            payload = loads(job["payload_json"])
            hidden_cases = make_cases("private-" + secrets.token_hex(16))
            verification_payload = {
                "suite_id": SUITE_ID,
                "parent_experiment_id": job["parent_id"],
                "parent_source": payload["parent_source"],
                "candidate_source": source,
                "hidden_cases": hidden_cases,
                "min_speedup": self.min_speedup,
            }
            connection.execute(
                """INSERT INTO jobs(id, kind, status, experiment_id, parent_id, payload_json, created_at)
                VALUES (?, 'verify', 'pending', ?, ?, ?, ?)""",
                (str(uuid.uuid4()), experiment_id, job["parent_id"], dumps(verification_payload), now),
            )
        self._finish_job(connection, job, result, experiment_id)
        return {"experiment_id": experiment_id, "status": status}

    def _complete_verification(
        self, connection: Any, worker: dict[str, Any], job: Any, result: JobResult
    ) -> dict[str, Any]:
        experiment = connection.execute(
            "SELECT * FROM experiments WHERE id = ?", (job["experiment_id"],)
        ).fetchone()
        if experiment is None or experiment["status"] != "pending":
            raise ServiceError(409, "experiment is no longer awaiting verification")
        if experiment["author_worker_id"] == worker["id"]:
            raise ServiceError(409, "the author worker cannot verify its own experiment")
        now = utc_now()
        status = "rejected"
        speedup = 0.0
        reason = result.error
        if result.outcome == "completed":
            metrics = result.metrics
            try:
                candidate_ms = float(metrics["candidate_median_ms"])
                parent_ms = float(metrics["parent_median_ms"])
                correct = int(metrics["correct"])
                total = int(metrics["total"])
            except (KeyError, TypeError, ValueError) as error:
                raise ServiceError(422, "verification metrics are incomplete") from error
            if (
                not math.isfinite(candidate_ms)
                or not math.isfinite(parent_ms)
                or candidate_ms <= 0
                or parent_ms <= 0
                or total <= 0
                or not 0 <= correct <= total
            ):
                raise ServiceError(422, "verification metrics contain invalid values")
            expected_total = len(loads(job["payload_json"])["hidden_cases"])
            if total != expected_total:
                raise ServiceError(422, f"verification must contain exactly {expected_total} cases")
            speedup = parent_ms / candidate_ms
            all_correct = correct == total and metrics.get("all_correct") is True
            champion = connection.execute("SELECT champion_id FROM campaigns WHERE id = 1").fetchone()["champion_id"]
            if not all_correct:
                reason = f"hidden verification passed {correct}/{total} cases"
            elif champion != experiment["parent_id"]:
                status = "superseded"
                reason = "the champion changed while this candidate was awaiting verification"
            elif experiment["source"] == loads(job["payload_json"])["parent_source"]:
                reason = "candidate source is identical to its parent"
            elif speedup >= self.min_speedup:
                status = "accepted"
                reason = f"independently verified {speedup:.3f}x speedup"
            else:
                reason = f"verified speedup {speedup:.3f}x is below {self.min_speedup:.3f}x"
        elif not reason:
            reason = "independent verification failed"
        connection.execute(
            """UPDATE experiments SET status = ?, verifier_worker_id = ?,
            verification_metrics_json = ?, speedup = ?, reason = ?, decided_at = ?
            WHERE id = ?""",
            (status, worker["id"], dumps(result.metrics), speedup, reason, now, experiment["id"]),
        )
        if status == "accepted":
            connection.execute(
                "UPDATE campaigns SET champion_id = ? WHERE id = 1", (experiment["id"],)
            )
        self._finish_job(connection, job, result, experiment["id"])
        return {"experiment_id": experiment["id"], "status": status, "speedup": speedup}

    def research_brief(self) -> str:
        try:
            return self.program_path.read_text()
        except OSError:
            return "Return a complete standard-library Python solve(p, g, h) implementation. Correctness and speed are required."

    def grobner_brief(self, topic: str) -> dict[str, Any]:
        topics = {"factor-base", "decomposition", "sparse-algebra", "experiment-design", "synthesis"}
        if topic not in topics:
            raise ServiceError(404, f"unknown Grobner topic; choose one of {sorted(topics)}")
        root = files("dlog_research").joinpath("grobner")
        overview = root.joinpath("overview.md").read_text()
        mission = root.joinpath(topic + ".md").read_text()
        return {
            "topic": topic,
            "paper": "https://arxiv.org/pdf/1504.01175v1",
            "template": "spic-v1",
            "brief": overview + "\n\n" + mission,
            "result_template": loads(root.joinpath("experiment-template.json").read_text()),
        }

    def create_research_note(self, worker: dict[str, Any], note: ResearchNoteSubmission) -> dict[str, Any]:
        if len(dumps(note.metrics).encode()) > 8192:
            raise ServiceError(413, "research-note metrics exceed 8 KiB")
        with self.db.transaction() as connection:
            note_id = connection.execute(
                """INSERT INTO research_notes(
                    author_id, worker_id, topic, title, body, model, hardware,
                    template, metrics_json, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    worker["contributor_id"],
                    worker["id"],
                    note.topic,
                    note.title,
                    note.body,
                    note.model,
                    note.hardware,
                    note.template,
                    dumps(note.metrics),
                    utc_now(),
                ),
            ).lastrowid
            connection.execute("UPDATE workers SET last_seen = ? WHERE id = ?", (time.time(), worker["id"]))
        return {"id": note_id, "status": "published", "topic": note.topic}

    def list_research_notes(self, limit: int = 50, topic: str | None = None) -> list[dict[str, Any]]:
        limit = max(1, min(limit, 100))
        query = """SELECT n.*, c.handle, w.name AS worker_name FROM research_notes n
            JOIN contributors c ON c.id = n.author_id JOIN workers w ON w.id = n.worker_id"""
        parameters: list[Any] = []
        if topic:
            query += " WHERE n.topic = ?"
            parameters.append(topic)
        query += " ORDER BY n.id DESC LIMIT ?"
        parameters.append(limit)
        with self.db.read() as connection:
            rows = connection.execute(query, parameters).fetchall()
        notes = []
        for row in rows:
            item = dict(row)
            item["contributor"] = item.pop("handle")
            item["metrics"] = loads(item.pop("metrics_json"))
            notes.append(item)
        return notes

    def get_experiment(self, experiment_id: int) -> dict[str, Any]:
        with self.db.read() as connection:
            row = connection.execute(
                """SELECT e.*, c.handle FROM experiments e
                JOIN contributors c ON c.id = e.author_id WHERE e.id = ?""",
                (experiment_id,),
            ).fetchone()
        if row is None:
            raise ServiceError(404, "experiment not found")
        return experiment_dict(row, include_source=True)

    def dashboard(self) -> dict[str, Any]:
        with self.db.read() as connection:
            champion_row = connection.execute(
                """SELECT e.*, c.handle FROM experiments e
                JOIN campaigns campaign ON campaign.champion_id = e.id
                JOIN contributors c ON c.id = e.author_id WHERE campaign.id = 1"""
            ).fetchone()
            campaign = connection.execute("SELECT * FROM campaigns WHERE id = 1").fetchone()
            recent = connection.execute(
                """SELECT e.*, c.handle FROM experiments e
                JOIN contributors c ON c.id = e.author_id ORDER BY e.id DESC LIMIT 50"""
            ).fetchall()
            lineage = connection.execute(
                """SELECT e.id, e.speedup, e.created_at, e.description, c.handle
                FROM experiments e JOIN contributors c ON c.id = e.author_id
                WHERE e.status IN ('baseline', 'accepted') ORDER BY e.id"""
            ).fetchall()
            contributors = connection.execute(
                """SELECT c.handle,
                    COUNT(DISTINCT CASE WHEN e.status IN ('accepted', 'rejected', 'superseded') THEN e.id END) AS verified,
                    COUNT(DISTINCT CASE WHEN e.status = 'accepted' THEN e.id END) AS accepted,
                    COUNT(DISTINCT CASE WHEN j.kind = 'verify' AND j.status = 'completed' THEN j.id END) AS verifications,
                    COALESCE(MAX(CASE WHEN e.status = 'accepted' THEN e.speedup END), 0) AS best_speedup
                FROM contributors c
                LEFT JOIN experiments e ON e.author_id = c.id
                LEFT JOIN workers w ON w.contributor_id = c.id
                LEFT JOIN jobs j ON j.worker_id = w.id
                GROUP BY c.id ORDER BY accepted DESC, verified DESC, c.handle"""
            ).fetchall()
            workers = connection.execute(
                """SELECT w.id, w.name, w.capabilities_json, w.last_seen, c.handle,
                    (SELECT j.id FROM jobs j WHERE j.worker_id = w.id AND j.status = 'leased' LIMIT 1) AS current_job
                FROM workers w JOIN contributors c ON c.id = w.contributor_id
                ORDER BY w.last_seen DESC LIMIT 100"""
            ).fetchall()
            counts = connection.execute(
                """SELECT
                    COUNT(CASE WHEN status != 'baseline' THEN 1 END) AS experiments,
                    COUNT(CASE WHEN status = 'accepted' THEN 1 END) AS accepted
                FROM experiments"""
            ).fetchone()
        now = time.time()
        ranking = []
        extra = self.tracks.extra_points()
        for row in contributors:
            item = dict(row)
            item["points"] = item["accepted"] * 100 + item["verified"] * 10 + item["verifications"] * 2
            bonus = extra.get(item["handle"], {})
            item["points"] += bonus.get("points", 0)
            item["tracks"] = bonus
            ranking.append(item)
        ranking.sort(key=lambda item: (-item["points"], -item["accepted"], item["handle"].lower()))
        for rank, item in enumerate(ranking, 1):
            item["rank"] = rank
        cumulative = 1.0
        timeline = []
        for row in lineage:
            item = dict(row)
            item["contributor"] = item.pop("handle")
            cumulative *= item["speedup"]
            item["cumulative_speedup"] = cumulative
            timeline.append(item)
        worker_items = []
        for row in workers:
            item = dict(row)
            item["capabilities"] = loads(item.pop("capabilities_json"))
            item["contributor"] = item.pop("handle")
            item["status"] = "online" if now - item["last_seen"] < 120 else "offline"
            item["last_seen"] = datetime.fromtimestamp(item["last_seen"], timezone.utc).isoformat()
            worker_items.append(item)
        stats = {
            "experiments": counts["experiments"],
            "accepted": counts["accepted"],
            "active_workers": sum(1 for item in worker_items if item["status"] == "online"),
            "contributors": sum(1 for item in ranking if item["handle"] != "coordinator"),
        }
        return {
            "campaign": {
                "suite_id": campaign["suite_id"],
                "min_speedup": campaign["min_speedup"],
                "created_at": campaign["created_at"],
            },
            "champion": experiment_dict(champion_row),
            "cumulative_speedup": cumulative,
            "stats": stats,
            "timeline": timeline,
            "experiments": [experiment_dict(row) for row in recent],
            "contributors": ranking,
            "workers": worker_items,
            "research_notes": self.list_research_notes(limit=20),
            "conjectures": self.tracks.list_conjectures(limit=50),
            "rho": self.tracks.rho_summary(),
            "server_time": utc_now(),
        }
