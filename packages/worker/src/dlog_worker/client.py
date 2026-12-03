from __future__ import annotations

from typing import Any

import httpx


class CoordinatorClient:
    def __init__(self, server: str, token: str | None = None, timeout: float = 45):
        self.server = server.rstrip("/")
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        self.client = httpx.Client(base_url=self.server, headers=headers, timeout=timeout)

    def close(self) -> None:
        self.client.close()

    def register(
        self,
        contributor: str,
        name: str,
        registration_key: str | None = None,
        capabilities: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        response = self.client.post(
            "/api/workers/register",
            json={
                "contributor": contributor,
                "name": name,
                "capabilities": capabilities or {"sandbox": "docker", "suite": "safe-prime-v1"},
                "registration_key": registration_key,
            },
        )
        response.raise_for_status()
        credentials = response.json()
        self.client.headers["Authorization"] = f"Bearer {credentials['token']}"
        return credentials

    def claim(self) -> dict[str, Any] | None:
        response = self.client.post("/api/jobs/claim")
        response.raise_for_status()
        return response.json()["job"]

    def complete(self, job_id: str, result: dict[str, Any]) -> dict[str, Any]:
        response = self.client.post(f"/api/jobs/{job_id}/complete", json=result)
        response.raise_for_status()
        return response.json()

    def update_profile(self, profile: dict) -> None:
        response = self.client.post("/api/workers/profile", json=profile)
        response.raise_for_status()

    def heartbeat(self) -> None:
        response = self.client.post("/api/workers/heartbeat")
        response.raise_for_status()

    def grobner_brief(self, topic: str) -> dict[str, Any]:
        response = self.client.get(f"/api/grobner-brief/{topic}")
        response.raise_for_status()
        return response.json()

    def research_notes(self, limit: int = 20) -> list[dict[str, Any]]:
        response = self.client.get("/api/research-notes", params={"limit": limit})
        response.raise_for_status()
        return response.json()

    def submit_note(self, note: dict[str, Any]) -> dict[str, Any]:
        response = self.client.post("/api/research-notes", json=note)
        response.raise_for_status()
        return response.json()

    # ------------------------------------------------------------- discovery / rho tracks
    def conjecture_claim(self) -> dict[str, Any]:
        response = self.client.post("/api/conjectures/claim")
        response.raise_for_status()
        return response.json()["job"]

    def submit_conjecture(self, record: dict[str, Any]) -> dict[str, Any]:
        response = self.client.post("/api/conjectures", json=record, timeout=1200)
        response.raise_for_status()
        return response.json()

    def rho_claim(self, kinds: str = "verify,dp,improve") -> dict[str, Any] | None:
        response = self.client.post("/api/rho/claim", params={"kinds": kinds})
        response.raise_for_status()
        return response.json()["job"]

    def rho_complete(self, job_id: str, result: dict[str, Any]) -> dict[str, Any]:
        response = self.client.post(f"/api/rho/jobs/{job_id}/complete", json=result)
        response.raise_for_status()
        return response.json()

    def submit_points(self, task_id: int, points: list[list[str]], steps: int) -> dict[str, Any]:
        response = self.client.post(f"/api/rho/tasks/{task_id}/points", json={"points": points, "steps": steps})
        response.raise_for_status()
        return response.json()
