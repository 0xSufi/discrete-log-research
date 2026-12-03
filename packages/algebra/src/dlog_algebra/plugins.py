from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable, Protocol

from .boolean import ChainedS3System
from .macaulay import EliminationResult, GradedLexOrder, MacaulayMatrix, eliminate_bitset
from .sat import SatResult, solve_minisat


class TermOrder(Protocol):
    name: str

    def up_to(self, variables: int, degree: int) -> list[tuple[int, ...]]: ...


class DegreeScheduler(Protocol):
    def degrees(self, maximum: int) -> list[int]: ...


class EliminationBackend(Protocol):
    name: str

    def eliminate(self, matrix: MacaulayMatrix) -> EliminationResult: ...


class NonlinearBackend(Protocol):
    name: str

    def solve(self, system: ChainedS3System) -> SatResult: ...


@dataclass
class FixedDegreeScheduler:
    def degrees(self, maximum: int) -> list[int]:
        return [maximum]


@dataclass
class IncreasingDegreeScheduler:
    def degrees(self, maximum: int) -> list[int]:
        return list(range(2, maximum + 1))


@dataclass
class BitsetEliminationBackend:
    name: str = "bitset-gf2"

    def eliminate(self, matrix: MacaulayMatrix) -> EliminationResult:
        return eliminate_bitset(matrix)


@dataclass
class MiniSatBackend:
    name: str = "minisat22"

    def solve(self, system: ChainedS3System) -> SatResult:
        return solve_minisat(system)


class PluginRegistry:
    def __init__(self):
        self.factories: dict[str, dict[str, Callable[..., Any]]] = {
            "term_order": {},
            "degree_scheduler": {},
            "elimination": {},
            "nonlinear": {},
        }

    def register(self, kind: str, name: str, factory: Callable[..., Any]) -> None:
        if kind not in self.factories:
            raise KeyError(f"unknown plugin kind {kind}")
        self.factories[kind][name] = factory

    def create(self, kind: str, name: str) -> Any:
        try:
            return self.factories[kind][name]()
        except KeyError as error:
            available = sorted(self.factories.get(kind, {}))
            raise KeyError(f"unknown {kind} plugin {name}; available: {available}") from error

    def available(self) -> dict[str, list[str]]:
        return {kind: sorted(factories) for kind, factories in self.factories.items()}


registry = PluginRegistry()
registry.register("term_order", "graded-lex", GradedLexOrder)
registry.register("degree_scheduler", "fixed-degree", FixedDegreeScheduler)
registry.register("degree_scheduler", "increasing-degree", IncreasingDegreeScheduler)
registry.register("elimination", "bitset-gf2", BitsetEliminationBackend)
registry.register("nonlinear", "minisat22", MiniSatBackend)


@dataclass
class StrategyResult:
    matrix: MacaulayMatrix
    elimination: EliminationResult
    nonlinear: SatResult
    elapsed_seconds: float
    schedule: list[dict]

    def metadata(self) -> dict:
        return {
            "macaulay": self.matrix.metadata(),
            "elimination": self.elimination.metadata(),
            "nonlinear": self.nonlinear.metadata(),
            "schedule": self.schedule,
            "elapsed_seconds": self.elapsed_seconds,
        }


@dataclass
class Strategy:
    degree: int = 4
    term_order: str = "graded-lex"
    elimination: str = "bitset-gf2"
    nonlinear: str = "minisat22"
    scheduler: str = "fixed-degree"

    def run(self, system: ChainedS3System) -> StrategyResult:
        started = time.perf_counter()
        order = registry.create("term_order", self.term_order)
        eliminator = registry.create("elimination", self.elimination)
        scheduler = registry.create("degree_scheduler", self.scheduler)
        required_degree = max(polynomial.degree for polynomial in system.equations)
        schedule = []
        matrix = None
        elimination = None
        for degree in scheduler.degrees(self.degree):
            if degree < 2:
                raise ValueError("scheduled Macaulay degrees must be at least two")
            if degree < required_degree:
                continue
            matrix = MacaulayMatrix.from_system(system, degree, order)
            elimination = eliminator.eliminate(matrix)
            schedule.append({"macaulay": matrix.metadata(), "elimination": elimination.metadata()})
        if not schedule:
            raise ValueError("degree scheduler produced no Macaulay steps")
        solver = registry.create("nonlinear", self.nonlinear)
        nonlinear = solver.solve(system)
        return StrategyResult(matrix, elimination, nonlinear, time.perf_counter() - started, schedule)
