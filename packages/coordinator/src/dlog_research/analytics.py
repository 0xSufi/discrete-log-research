"""Privacy-preserving traffic statistics for the admin dashboard.

Counts page loads, API calls and MCP calls per day, hour, country and device class. The country
comes from Cloudflare's ``CF-IPCountry`` header (absent when the coordinator is not behind
Cloudflare, shown as "unknown"). No IP address or user agent is stored: a visitor is a hash of
(IP, user agent) under a random salt that is replaced every UTC day, so unique visitors can be
counted within a day but nobody can be followed from one day to the next. Rows older than
``RETENTION_DAYS`` are deleted.
"""
from __future__ import annotations

import hashlib
import re
import secrets
import threading
import time
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS traffic (
    day TEXT NOT NULL,
    hour INTEGER NOT NULL,
    country TEXT NOT NULL,
    kind TEXT NOT NULL,
    device TEXT NOT NULL,
    visitor TEXT NOT NULL,
    hits INTEGER NOT NULL,
    PRIMARY KEY (day, hour, country, kind, device, visitor)
);
CREATE TABLE IF NOT EXISTS traffic_salt (day TEXT PRIMARY KEY, salt TEXT NOT NULL);
"""
RETENTION_DAYS = 90
FLUSH_SECONDS = 15.0
BOT = re.compile(r"bot|crawl|spider|slurp|preview|monitor|uptime|curl|wget|headless|lighthouse", re.I)
APP = re.compile(r"python|httpx|aiohttp|node-fetch|undici|axios|go-http|okhttp|claude|mcp|anthropic|openai", re.I)
MOBILE = re.compile(r"mobi|android|iphone|ipad|tablet", re.I)


def classify_path(method: str, path: str) -> str | None:
    if path in ("/", "/index.html"):
        return "page"
    if path.startswith("/mcp"):
        return "mcp"
    if path.startswith("/api/") and not path.startswith("/api/admin"):
        return "api"
    return None  # static files, admin and docs are not counted


def classify_device(user_agent: str) -> str:
    if not user_agent or BOT.search(user_agent):
        return "bot"
    if APP.search(user_agent):
        return "app"
    return "mobile" if MOBILE.search(user_agent) else "desktop"


def _today(now: float | None = None) -> datetime:
    return datetime.fromtimestamp(time.time() if now is None else now, tz=timezone.utc)


class Analytics:
    def __init__(self, db: Any) -> None:
        self.db = db
        with db.transaction() as connection:
            connection.executescript(SCHEMA)
        self._lock = threading.Lock()
        self._pending: Counter[tuple[str, int, str, str, str, str]] = Counter()
        self._salt: tuple[str, str] | None = None
        self._last_flush = time.time()

    def _salt_for(self, day: str) -> str:
        if self._salt and self._salt[0] == day:
            return self._salt[1]
        with self.db.transaction() as connection:
            row = connection.execute("SELECT salt FROM traffic_salt WHERE day = ?", (day,)).fetchone()
            if row is None:
                salt = secrets.token_hex(16)
                connection.execute("INSERT INTO traffic_salt (day, salt) VALUES (?, ?)", (day, salt))
                connection.execute("DELETE FROM traffic_salt WHERE day < ?", (day,))  # yesterday's visitors become unlinkable
            else:
                salt = row["salt"]
        self._salt = (day, salt)
        return salt

    def record(self, kind: str, ip: str, user_agent: str, country: str | None) -> None:
        now = _today()
        day = now.strftime("%Y-%m-%d")
        country = (country or "").upper()
        if not re.fullmatch(r"[A-Z][A-Z0-9]", country) or country == "XX":
            country = "??"
        with self._lock:
            visitor = hashlib.sha256(f"{self._salt_for(day)}|{ip}|{user_agent[:200]}".encode()).hexdigest()[:16]
            self._pending[(day, now.hour, country, kind, classify_device(user_agent), visitor)] += 1
            due = time.time() - self._last_flush > FLUSH_SECONDS
        if due:
            self.flush()

    def flush(self) -> None:
        with self._lock:
            pending, self._pending = self._pending, Counter()
            self._last_flush = time.time()
        if not pending:
            return
        cutoff = (_today() - timedelta(days=RETENTION_DAYS)).strftime("%Y-%m-%d")
        with self.db.transaction() as connection:
            connection.executemany(
                "INSERT INTO traffic (day, hour, country, kind, device, visitor, hits) VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT (day, hour, country, kind, device, visitor) DO UPDATE SET hits = hits + excluded.hits",
                [(*key, hits) for key, hits in pending.items()])
            connection.execute("DELETE FROM traffic WHERE day < ?", (cutoff,))

    def report(self, days: int = 30) -> dict[str, Any]:
        self.flush()
        days = max(1, min(RETENTION_DAYS, int(days)))
        now = _today()
        today = now.strftime("%Y-%m-%d")
        dates = [(now - timedelta(days=i)).strftime("%Y-%m-%d") for i in range(days - 1, -1, -1)]
        since = dates[0]
        week = (now - timedelta(days=6)).strftime("%Y-%m-%d")
        humans = "device != 'bot'"
        with self.db.read() as c:
            q = lambda sql, *args: c.execute(sql, args).fetchall()  # noqa: E731
            daily = {r["day"]: dict(r) for r in q(
                f"SELECT day, COUNT(DISTINCT CASE WHEN {humans} THEN visitor END) AS visitors, "
                "SUM(CASE WHEN kind = 'page' AND device != 'bot' THEN hits ELSE 0 END) AS views, "
                "SUM(CASE WHEN kind = 'api' THEN hits ELSE 0 END) AS api, SUM(CASE WHEN kind = 'mcp' THEN hits ELSE 0 END) AS mcp, "
                "SUM(CASE WHEN device = 'bot' THEN hits ELSE 0 END) AS bots "
                "FROM traffic WHERE day >= ? GROUP BY day", since)}
            hourly = {r["hour"]: r["hits"] for r in q(
                f"SELECT hour, SUM(hits) AS hits FROM traffic WHERE day = ? AND {humans} GROUP BY hour", today)}
            countries = [dict(r) for r in q(
                f"SELECT country, COUNT(DISTINCT day || visitor) AS visitors, SUM(CASE WHEN kind = 'page' THEN hits ELSE 0 END) AS views, "
                "SUM(CASE WHEN kind = 'mcp' THEN hits ELSE 0 END) AS mcp, SUM(hits) AS hits "
                f"FROM traffic WHERE day >= ? AND {humans} GROUP BY country ORDER BY visitors DESC, hits DESC LIMIT 25", since)]
            devices = {r["device"]: r["visitors"] for r in q(
                "SELECT device, COUNT(DISTINCT day || visitor) AS visitors FROM traffic WHERE day >= ? GROUP BY device", since)}
            kinds = {r["kind"]: r["hits"] for r in q(
                f"SELECT kind, SUM(hits) AS hits FROM traffic WHERE day >= ? AND {humans} GROUP BY kind", since)}
            week_visitors = q(f"SELECT COUNT(DISTINCT day || visitor) AS n FROM traffic WHERE day >= ? AND {humans}", week)[0]["n"]
            period_visitors = q(f"SELECT COUNT(DISTINCT day || visitor) AS n FROM traffic WHERE day >= ? AND {humans}", since)[0]["n"]
            n_countries = q(f"SELECT COUNT(DISTINCT country) AS n FROM traffic WHERE day >= ? AND {humans} AND country != '??'", since)[0]["n"]
            signups = {r["day"]: r["n"] for r in q(
                "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS n FROM contributors WHERE created_at >= ? GROUP BY day", since)}
        series = [{"day": d, "visitors": daily.get(d, {}).get("visitors") or 0, "views": daily.get(d, {}).get("views") or 0,
                   "api": daily.get(d, {}).get("api") or 0, "mcp": daily.get(d, {}).get("mcp") or 0,
                   "bots": daily.get(d, {}).get("bots") or 0, "signups": signups.get(d, 0)} for d in dates]
        t = series[-1]
        y = series[-2] if len(series) > 1 else {"visitors": 0, "views": 0}
        return {
            "days": days, "today": today, "timezone": "UTC",
            "kpis": {"visitors_today": t["visitors"], "visitors_yesterday": y["visitors"], "views_today": t["views"],
                     "views_yesterday": y["views"], "mcp_today": t["mcp"], "api_today": t["api"], "visitors_7d": week_visitors,
                     "visitors_period": period_visitors, "countries": n_countries, "signups_period": sum(signups.values())},
            "daily": series, "hourly": [hourly.get(h, 0) for h in range(24)], "hour_now": now.hour,
            "countries": countries, "devices": devices, "kinds": kinds,
            "note": "Visitors are distinct per UTC day (salted hash, no IPs kept); multi-day totals add up daily visitors.",
        }
