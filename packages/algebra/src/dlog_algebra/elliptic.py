from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from typing import Iterable

from .fields import GF2Extension


@dataclass(frozen=True)
class Point:
    x: int | None = None
    y: int | None = None

    @property
    def is_infinity(self) -> bool:
        return self.x is None


INFINITY = Point()


@dataclass(frozen=True)
class RelationCertificate:
    valid: bool
    factor_points: list[Point]
    intermediate: Point
    target: Point
    first_sum: Point
    second_sum: Point

    def as_dict(self) -> dict:
        def encode(point: Point) -> dict:
            return {"x": point.x, "y": point.y}

        return {
            "valid": self.valid,
            "factor_points": [encode(point) for point in self.factor_points],
            "intermediate": encode(self.intermediate),
            "target": encode(self.target),
            "first_sum_is_infinity": self.first_sum.is_infinity,
            "second_sum_is_infinity": self.second_sum.is_infinity,
        }


class BinaryCurve:
    def __init__(self, field: GF2Extension, a: int, b: int):
        if b == 0:
            raise ValueError("B must be nonzero for the nonsingular short binary curve")
        self.field = field
        self.a = a
        self.b = b

    def rhs(self, x: int) -> int:
        return self.field.power(x, 3) ^ self.field.multiply(self.a, self.field.square(x)) ^ self.b

    def contains(self, point: Point) -> bool:
        if point.is_infinity:
            return True
        x, y = point.x, point.y
        left = self.field.square(y) ^ self.field.multiply(x, y)
        return left == self.rhs(x)

    def negate(self, point: Point) -> Point:
        if point.is_infinity:
            return point
        return Point(point.x, point.x ^ point.y)

    def add(self, left: Point, right: Point) -> Point:
        if left.is_infinity:
            return right
        if right.is_infinity:
            return left
        x1, y1, x2, y2 = left.x, left.y, right.x, right.y
        if x1 == x2:
            if y1 != y2 or x1 == 0:
                return INFINITY
            slope = x1 ^ self.field.divide(y1, x1)
        else:
            slope = self.field.divide(y1 ^ y2, x1 ^ x2)
        x3 = self.field.square(slope) ^ slope ^ x1 ^ x2 ^ self.a
        y3 = self.field.multiply(slope, x1 ^ x3) ^ x3 ^ y1
        return Point(x3, y3)

    def scalar_multiply(self, scalar: int, point: Point) -> Point:
        if scalar < 0:
            return self.scalar_multiply(-scalar, self.negate(point))
        result = INFINITY
        addend = point
        while scalar:
            if scalar & 1:
                result = self.add(result, addend)
            addend = self.add(addend, addend)
            scalar >>= 1
        return result

    def points_from_x(self, x: int) -> list[Point]:
        roots = self.field.solve_quadratic(1, x, self.rhs(x))
        points = [Point(x, y) for y in roots]
        if any(not self.contains(point) for point in points):
            raise ArithmeticError("quadratic root reconstruction failed")
        return points

    @cached_property
    def points(self) -> list[Point]:
        points = [INFINITY]
        for x in range(self.field.size):
            points.extend(self.points_from_x(x))
        return points

    def s3(self, first: int, second: int, third: int) -> int:
        pairwise = self.field.multiply(first, second) ^ self.field.multiply(first, third) ^ self.field.multiply(second, third)
        triple = self.field.multiply(self.field.multiply(first, second), third)
        return self.field.square(pairwise) ^ triple ^ self.b

    def certify_chained_relation(
        self,
        factor_x: list[int],
        intermediate_x: int,
        target: Point,
    ) -> RelationCertificate:
        if len(factor_x) != 3 or target.is_infinity:
            return RelationCertificate(False, [], INFINITY, target, INFINITY, INFINITY)
        factor_options = [self.points_from_x(x) for x in factor_x]
        intermediate_options = self.points_from_x(intermediate_x)
        if any(not options for options in factor_options) or not intermediate_options:
            return RelationCertificate(False, [], INFINITY, target, INFINITY, INFINITY)
        for first in factor_options[0]:
            for second in factor_options[1]:
                for third in factor_options[2]:
                    for intermediate in intermediate_options:
                        first_sum = self.add(self.add(first, second), intermediate)
                        second_sum = self.add(self.add(intermediate, third), target)
                        if first_sum.is_infinity and second_sum.is_infinity:
                            points = [first, second, third]
                            return RelationCertificate(True, points, intermediate, target, first_sum, second_sum)
        return RelationCertificate(False, [], INFINITY, target, INFINITY, INFINITY)

    def sum(self, points: Iterable[Point]) -> Point:
        result = INFINITY
        for point in points:
            result = self.add(result, point)
        return result
