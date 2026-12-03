"""The latest commit of the project's GitHub repository, for the site footer (``GET /api/version``).

Sources, first that works:

1. The GitHub API for ``DLOG_GITHUB_REPO`` (``owner/name``), anonymously for a public repository or
   with ``DLOG_GITHUB_TOKEN`` (read-only) for a private one.
2. A local clone (``DLOG_GIT_DIR``, else the git checkout this package runs from): its
   ``origin/main``, which git moves on every push and fetch. A background ``git fetch`` every
   ``DLOG_GIT_FETCH_MINUTES`` (default 10, 0 = never) keeps it current when pushes come from elsewhere.

Results are cached for a minute, so the endpoint costs nothing per visitor.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

CACHE_SECONDS = 60.0


def _git_dir() -> Path | None:
    configured = os.getenv("DLOG_GIT_DIR")
    if configured:
        return Path(configured) if (Path(configured) / ".git").exists() else None
    for parent in Path(__file__).resolve().parents:
        if (parent / ".git").exists():
            return parent
    return None


def _git(repo: Path, *args: str, timeout: float = 10.0) -> str:
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True, timeout=timeout, check=True).stdout.strip()


def _web_url(remote: str) -> str | None:
    """git@host-alias:owner/name.git or https://github.com/owner/name(.git) -> https://github.com/owner/name"""
    match = re.search(r"github\.com[:/]([\w.-]+)/([\w.-]+?)(?:\.git)?/?$", remote)
    return f"https://github.com/{match.group(1)}/{match.group(2)}" if match else None


class VersionInfo:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cached: tuple[float, dict[str, Any]] | None = None
        self._repo = _git_dir()
        self._github_failed = 0.0  # back off after a failure: anonymous API calls are limited to 60 an hour
        minutes = float(os.getenv("DLOG_GIT_FETCH_MINUTES", "10"))
        if self._repo and minutes > 0:
            threading.Thread(target=self._fetch_loop, args=(minutes * 60,), daemon=True, name="git-fetch").start()

    def _fetch_loop(self, every: float) -> None:
        while True:
            try:
                _git(self._repo, "fetch", "--quiet", "origin", "main", timeout=60)
                with self._lock:
                    self._cached = None
            except Exception:  # offline or no access: keep the last known ref
                pass
            time.sleep(every)

    def _from_github(self) -> dict[str, Any] | None:
        repo = os.getenv("DLOG_GITHUB_REPO")
        if not repo and self._repo:
            try:
                url = _web_url(_git(self._repo, "remote", "get-url", "origin"))
                repo = url.split("github.com/", 1)[1] if url else None
            except Exception:
                repo = None
        if not repo or time.time() - self._github_failed < 900:
            return None
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "dlog-coordinator"}
        if os.getenv("DLOG_GITHUB_TOKEN"):
            headers["Authorization"] = f"Bearer {os.environ['DLOG_GITHUB_TOKEN']}"
        try:
            with urllib.request.urlopen(urllib.request.Request(f"https://api.github.com/repos/{repo}/commits/main", headers=headers), timeout=8) as response:
                data = json.load(response)
        except Exception:
            self._github_failed = time.time()
            return None
        return {"sha": data["sha"], "date": data["commit"]["committer"]["date"], "subject": data["commit"]["message"].split("\n", 1)[0],
                "url": data.get("html_url"), "repo_url": f"https://github.com/{repo}", "source": "github"}

    def _from_git(self) -> dict[str, Any] | None:
        if not self._repo:
            return None
        for ref in ("origin/main", "HEAD"):
            try:
                sha, date, subject = _git(self._repo, "log", "-1", "--format=%H%x00%cI%x00%s", ref).split("\x00", 2)
            except Exception:
                continue
            try:
                repo_url = _web_url(_git(self._repo, "remote", "get-url", "origin"))
            except Exception:
                repo_url = None
            return {"sha": sha, "date": date, "subject": subject, "repo_url": repo_url,
                    "url": f"{repo_url}/commit/{sha}" if repo_url else None, "source": "github (via local clone)" if ref == "origin/main" else "local"}
        return None

    def get(self) -> dict[str, Any]:
        with self._lock:
            if self._cached and time.time() - self._cached[0] < CACHE_SECONDS:
                return self._cached[1]
        info = self._from_github() or self._from_git() or {"sha": None}
        if info.get("sha"):
            info["short"] = info["sha"][:7]
        with self._lock:
            self._cached = (time.time(), info)
        return info
