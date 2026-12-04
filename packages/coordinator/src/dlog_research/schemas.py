from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class WorkerRegistration(BaseModel):
    model_config = ConfigDict(extra="forbid")

    contributor: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]{1,31}$")
    name: str = Field(min_length=1, max_length=80)
    capabilities: dict[str, Any] = Field(default_factory=dict)
    registration_key: str | None = Field(default=None, max_length=256)


class JobResult(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["completed", "failed"]
    description: str = Field(default="", max_length=500)
    source: str | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    error: str = Field(default="", max_length=4000)


class ResearchNoteSubmission(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: str = Field(pattern=r"^[a-z][a-z0-9-]{1,63}$")
    title: str = Field(min_length=3, max_length=200)
    body: str = Field(min_length=200, max_length=40000)
    model: str = Field(min_length=1, max_length=160)
    hardware: str = Field(min_length=1, max_length=200)
    template: str = Field(default="spic-v1", max_length=80)
    metrics: dict[str, Any] = Field(default_factory=dict)


class ConjectureSubmission(BaseModel):
    """A conjecture processed by a worker (propose → falsify → Lean). Re-checked by the coordinator."""

    model_config = ConfigDict(extra="ignore")

    status: Literal["falsified", "survived", "proved", "open", "invalid"]
    raw: Any = None
    conjecture: dict[str, Any] | None = None
    counterexample: dict[str, Any] | None = None
    falsification: dict[str, Any] = Field(default_factory=dict)
    proof_tactic: str | None = Field(default=None, max_length=4000)
    proof_scope: Literal["instances", "general"] = "instances"
    proof_attempts: list[Any] = Field(default_factory=list)
    model: str | None = Field(default=None, max_length=160)
    seeds: list[int] = Field(default_factory=list)


class DistinguishedPoints(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[list[str]] = Field(max_length=5000)
    steps: int = Field(default=0, ge=0, le=10**12)


class RhoTaskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str = Field(default="safe-prime", max_length=32)  # 'safe-prime' or a curve key/alias (validated by the service)
    bits: int | None = Field(default=None, ge=32, le=96)
    r: int = Field(default=32, ge=4, le=1024)
    theta_bits: int | None = Field(default=None, ge=2, le=28)
    seed: int | None = None
