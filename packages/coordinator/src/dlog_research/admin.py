"""Coordinator administration: live settings, moderation, server status and an audit log.

Every route in ``/api/admin`` needs the ``X-Admin-Key`` header (``DLOG_ADMIN_KEY``). Keys are compared in
constant time, and an address that sends too many wrong keys is locked out for an hour.
"""
from __future__ import annotations

import hmac
import json
import os
import shutil
import time
from pathlib import Path
from typing import Any

ADMIN_SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS bans (
    contributor_id INTEGER PRIMARY KEY REFERENCES contributors(id),
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS admin_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    at TEXT NOT NULL,
    ip TEXT NOT NULL DEFAULT '',
    action TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}'
);
"""

# name: (default, type, description) — the panel renders a form from this table
SETTINGS: dict[str, tuple[Any, type, str]] = {
    "registration_open": (True, bool, "Allow new contributors and workers to sign up"),
    "registrations_per_ip_hour": (10, int, "Sign-ups allowed per IP address per hour"),
    "evaluations_per_hour": (20, int, "Hand-written conjectures the coordinator checks per contributor per hour"),
    "auto_tasks": (True, bool, "Open the next rho puzzle automatically after each solve"),
    "task_ladder": ("64,72,80,88,96", str, "Puzzle sizes in bits for the automatic ladder"),
    "announcement": ("", str, "Banner shown at the top of every page (empty for none)"),
}

STARTED = time.time()
FAILED_LIMIT = 10


class AdminError(Exception):
    def __init__(self, status: int, detail: str):
        super().__init__(detail)
        self.status, self.detail = status, detail


class AdminService:
    def __init__(self, research: Any):
        self.research = research
        self.db = research.db
        self.failures: dict[str, list[float]] = {}
        with self.db.transaction() as connection:
            connection.executescript(ADMIN_SCHEMA)

    # ------------------------------------------------------------------ auth
    def check(self, key: str | None, ip: str) -> None:
        now = time.time()
        recent = [t for t in self.failures.get(ip, []) if now - t < 3600]
        self.failures[ip] = recent
        if len(recent) >= FAILED_LIMIT:
            raise AdminError(429, "too many wrong admin keys from this address; locked for an hour")
        expected = os.getenv("DLOG_ADMIN_KEY") or ""
        if not key:
            raise AdminError(403, "admin key required")
        if not expected or not hmac.compare_digest(key.encode(), expected.encode()):
            recent.append(now)  # only wrong guesses count towards the lockout
            raise AdminError(403, "wrong admin key")
        self.failures.pop(ip, None)

    def log(self, ip: str, action: str, **detail: Any) -> None:
        with self.db.transaction() as connection:
            connection.execute("INSERT INTO admin_log(at, ip, action, detail_json) VALUES (?, ?, ?, ?)",
                               (self.research.tracks.now(), ip, action, json.dumps(detail, default=str)))

    # ------------------------------------------------------------------ settings
    def setting(self, name: str) -> Any:
        default = SETTINGS[name][0]
        try:
            with self.db.read() as connection:
                row = connection.execute("SELECT value_json FROM settings WHERE key = ?", (name,)).fetchone()
        except Exception:  # table missing on a brand-new database during startup
            return default
        return default if row is None else json.loads(row["value_json"])

    def settings(self) -> list[dict[str, Any]]:
        return [{"key": k, "value": self.setting(k), "default": d, "type": t.__name__, "description": text}
                for k, (d, t, text) in SETTINGS.items()]

    def update_settings(self, changes: dict[str, Any]) -> dict[str, Any]:
        clean: dict[str, Any] = {}
        for key, value in changes.items():
            if key not in SETTINGS:
                raise AdminError(422, f"unknown setting {key}")
            kind = SETTINGS[key][1]
            if kind is bool and not isinstance(value, bool):
                raise AdminError(422, f"{key} must be true or false")
            if kind is int:
                if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 100_000:
                    raise AdminError(422, f"{key} must be an integer between 0 and 100000")
            if kind is str:
                value = str(value)[:500]
            if key == "task_ladder":
                try:
                    bits = [int(b) for b in value.split(",") if b.strip()]
                except ValueError as error:
                    raise AdminError(422, "task_ladder must be comma-separated bit sizes") from error
                if not bits or any(not 32 <= b <= 96 for b in bits):
                    raise AdminError(422, "task_ladder sizes must be between 32 and 96 bits")
                value = ",".join(str(b) for b in sorted(set(bits)))
            clean[key] = value
        now = self.research.tracks.now()
        with self.db.transaction() as connection:
            for key, value in clean.items():
                connection.execute("""INSERT INTO settings(key, value_json, updated_at) VALUES (?, ?, ?)
                    ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at""",
                                   (key, json.dumps(value), now))
        return clean

    # ------------------------------------------------------------------ status
    def overview(self) -> dict[str, Any]:
        path = Path(self.db.path) if hasattr(self.db, "path") else None
        with self.db.read() as connection:
            def count(sql: str, *args: Any) -> int:
                return connection.execute(sql, args).fetchone()[0]

            day_ago = time.time() - 86400
            counts = {
                "contributors": count("SELECT COUNT(*) FROM contributors WHERE handle != 'coordinator'"),
                "banned": count("SELECT COUNT(*) FROM bans"),
                "workers": count("SELECT COUNT(*) FROM workers"),
                "workers_active_24h": count("SELECT COUNT(*) FROM workers WHERE last_seen > ?", day_ago),
                "conjectures": count("SELECT COUNT(*) FROM conjectures"),
                "rho_experiments": count("SELECT COUNT(*) FROM rho_experiments"),
                "open_tasks": count("SELECT COUNT(*) FROM rho_tasks WHERE status = 'open'"),
                "solved_tasks": count("SELECT COUNT(*) FROM rho_tasks WHERE status = 'solved'"),
                "stored_points": count("SELECT COUNT(*) FROM rho_points"),
            }
            log = [dict(r) | {"detail": json.loads(r["detail_json"])} for r in connection.execute(
                "SELECT id, at, ip, action, detail_json FROM admin_log ORDER BY id DESC LIMIT 50")]
        for item in log:
            item.pop("detail_json", None)
        server: dict[str, Any] = {"uptime_s": round(time.time() - STARTED), "cpus": os.cpu_count()}
        try:
            server["load"] = [round(v, 2) for v in os.getloadavg()]
        except OSError:
            pass
        try:
            meminfo = dict(line.split(":", 1) for line in open("/proc/meminfo", encoding="utf-8"))
            server["mem_total_gb"] = round(int(meminfo["MemTotal"].split()[0]) / 2**20, 1)
            server["mem_available_gb"] = round(int(meminfo["MemAvailable"].split()[0]) / 2**20, 1)
        except (OSError, KeyError, ValueError):
            pass
        if path and path.exists():
            server["db_mb"] = round(path.stat().st_size / 2**20, 1)
            disk = shutil.disk_usage(path.parent)
            server["disk_free_gb"] = round(disk.free / 2**30, 1)
        return {"server": server, "counts": counts, "log": log, "settings": self.settings()}

    # ------------------------------------------------------------------ people
    def contributors(self) -> list[dict[str, Any]]:
        points = {c["handle"]: c for c in self.research.dashboard().get("contributors", [])}
        with self.db.read() as connection:
            rows = connection.execute(
                """SELECT c.id, c.handle, c.created_at, b.reason AS ban_reason, b.created_at AS banned_at,
                    (SELECT COUNT(*) FROM conjectures k WHERE k.author_id = c.id) AS conjectures,
                    (SELECT COUNT(*) FROM rho_experiments e WHERE e.author_id = c.id) AS rho
                FROM contributors c LEFT JOIN bans b ON b.contributor_id = c.id
                WHERE c.handle != 'coordinator' ORDER BY c.created_at DESC""").fetchall()
            workers = connection.execute(
                "SELECT id, name, contributor_id, capabilities_json, created_at, last_seen, token_hash FROM workers").fetchall()
        out = []
        for row in rows:
            mine = [w for w in workers if w["contributor_id"] == row["id"]]
            out.append({
                "handle": row["handle"], "joined": row["created_at"], "banned": row["ban_reason"] is not None,
                "ban_reason": row["ban_reason"], "banned_at": row["banned_at"],
                "points": (points.get(row["handle"]) or {}).get("points", 0),
                "conjectures": row["conjectures"], "rho_experiments": row["rho"],
                "workers": [{"id": w["id"], "name": w["name"], "created_at": w["created_at"], "last_seen": w["last_seen"],
                             "mode": json.loads(w["capabilities_json"] or "{}").get("mode"),
                             "revoked": w["token_hash"].startswith("revoked:")} for w in mine],
            })
        return out

    def _contributor_id(self, connection: Any, handle: str) -> int:
        row = connection.execute("SELECT id FROM contributors WHERE handle = ?", (handle,)).fetchone()
        if row is None or handle == "coordinator":
            raise AdminError(404, "no such contributor")
        return row["id"]

    def ban(self, handle: str, reason: str) -> None:
        with self.db.transaction() as connection:
            cid = self._contributor_id(connection, handle)
            connection.execute("""INSERT INTO bans(contributor_id, reason, created_at) VALUES (?, ?, ?)
                ON CONFLICT(contributor_id) DO UPDATE SET reason = excluded.reason""",
                               (cid, reason[:300], self.research.tracks.now()))

    def unban(self, handle: str) -> None:
        with self.db.transaction() as connection:
            connection.execute("DELETE FROM bans WHERE contributor_id = ?", (self._contributor_id(connection, handle),))

    def revoke_worker(self, worker_id: str) -> None:
        import secrets

        with self.db.transaction() as connection:
            done = connection.execute("UPDATE workers SET token_hash = ? WHERE id = ?",
                                      ("revoked:" + secrets.token_hex(16), worker_id)).rowcount
        if not done:
            raise AdminError(404, "no such worker")

    def purge(self, handle: str) -> dict[str, int]:
        """Erase a contributor and everything they submitted. Solved puzzles stay solved but lose the credit."""
        removed: dict[str, int] = {}
        with self.db.transaction() as connection:
            cid = self._contributor_id(connection, handle)
            workers = [r["id"] for r in connection.execute("SELECT id FROM workers WHERE contributor_id = ?", (cid,))]
            marks = ",".join("?" * len(workers)) or "NULL"
            if workers:
                connection.execute(f"""UPDATE rho_tasks SET
                    points_count = points_count - (SELECT COALESCE(SUM(points), 0) FROM rho_contributions rc
                        WHERE rc.task_id = rho_tasks.id AND rc.worker_id IN ({marks})),
                    steps_total = steps_total - (SELECT COALESCE(SUM(steps), 0) FROM rho_contributions rc
                        WHERE rc.task_id = rho_tasks.id AND rc.worker_id IN ({marks}))""", workers * 2)
                connection.execute(f"UPDATE rho_tasks SET solved_by = NULL WHERE solved_by IN ({marks})", workers)
                for table in ("rho_points", "rho_contributions", "jobs", "rho_jobs"):
                    removed[table] = connection.execute(f"DELETE FROM {table} WHERE worker_id IN ({marks})", workers).rowcount
                for column in ("verifier_worker_id", "author_worker_id"):
                    connection.execute(f"UPDATE rho_experiments SET {column} = NULL WHERE {column} IN ({marks})", workers)
                    connection.execute(f"UPDATE experiments SET {column} = NULL WHERE {column} IN ({marks})", workers)
            experiments = [r["id"] for r in connection.execute("SELECT id FROM rho_experiments WHERE author_id = ?", (cid,))]
            if experiments:
                emarks = ",".join("?" * len(experiments))
                connection.execute(f"DELETE FROM rho_jobs WHERE experiment_id IN ({emarks}) OR parent_id IN ({emarks})", experiments * 2)
                connection.execute(f"UPDATE rho_experiments SET parent_id = NULL WHERE parent_id IN ({emarks})", experiments)
                champion = connection.execute("SELECT champion_id FROM rho_campaign WHERE id = 1").fetchone()
                if champion and champion["champion_id"] in experiments:
                    raise AdminError(409, "this contributor authored the current rho champion; it cannot be erased")
            solver = [r["id"] for r in connection.execute("SELECT id FROM experiments WHERE author_id = ?", (cid,))]
            if solver:
                smarks = ",".join("?" * len(solver))
                campaign = connection.execute("SELECT champion_id FROM campaigns WHERE id = 1").fetchone()
                if campaign and campaign["champion_id"] in solver:
                    raise AdminError(409, "this contributor authored the current solver champion; it cannot be erased")
                connection.execute(f"DELETE FROM jobs WHERE experiment_id IN ({smarks}) OR parent_id IN ({smarks})", solver * 2)
                connection.execute(f"UPDATE experiments SET parent_id = NULL WHERE parent_id IN ({smarks})", solver)
                removed["solver_experiments"] = connection.execute("DELETE FROM experiments WHERE author_id = ?", (cid,)).rowcount
            removed["conjectures"] = connection.execute("DELETE FROM conjectures WHERE author_id = ?", (cid,)).rowcount
            removed["rho_experiments"] = connection.execute("DELETE FROM rho_experiments WHERE author_id = ?", (cid,)).rowcount
            removed["research_notes"] = connection.execute("DELETE FROM research_notes WHERE author_id = ?", (cid,)).rowcount
            removed["workers"] = connection.execute("DELETE FROM workers WHERE contributor_id = ?", (cid,)).rowcount
            connection.execute("DELETE FROM bans WHERE contributor_id = ?", (cid,))
            connection.execute("DELETE FROM contributors WHERE id = ?", (cid,))
        return removed

    # ------------------------------------------------------------------ content
    def delete_conjecture(self, conjecture_id: int) -> None:
        with self.db.transaction() as connection:
            if not connection.execute("DELETE FROM conjectures WHERE id = ?", (conjecture_id,)).rowcount:
                raise AdminError(404, "no such conjecture")

    def delete_task(self, task_id: int) -> dict[str, int]:
        with self.db.transaction() as connection:
            row = connection.execute("SELECT status FROM rho_tasks WHERE id = ?", (task_id,)).fetchone()
            if row is None:
                raise AdminError(404, "no such task")
            if row["status"] != "open":
                raise AdminError(409, "only open puzzles can be deleted; solved ones are part of the record")
            points = connection.execute("DELETE FROM rho_points WHERE task_id = ?", (task_id,)).rowcount
            connection.execute("DELETE FROM rho_contributions WHERE task_id = ?", (task_id,))
            connection.execute("DELETE FROM rho_tasks WHERE id = ?", (task_id,))
        self.research.tracks._walk_cache.pop(task_id, None)
        return {"points": points}

    def is_banned(self, contributor: str) -> str | None:
        with self.db.read() as connection:
            row = connection.execute("""SELECT b.reason FROM bans b JOIN contributors c ON c.id = b.contributor_id
                WHERE c.handle = ?""", (contributor,)).fetchone()
        return None if row is None else (row["reason"] or "banned")
