"""Reading model sizes out of model names and declared sizes."""
from __future__ import annotations

import re


def parse_params(text: str | None) -> dict[str, float | None]:
    """'35B', '35B-A3B', '0.5b', '8x7B', '1.1T-A55B' → total and active parameters in billions (None if unknown)."""
    if not text:
        return {"total": None, "active": None}
    s = str(text).lower()
    total = active = None
    moe = re.search(r"(\d+)\s*x\s*(\d+(?:\.\d+)?)\s*b\b", s)
    if moe:
        total = float(moe.group(1)) * float(moe.group(2))
    for match in re.finditer(r"(?<![\w.])a?(\d+(?:\.\d+)?)\s*([tbm])(?![a-z])", s):
        value = float(match.group(1)) * {"t": 1000, "b": 1, "m": 0.001}[match.group(2)]
        if match.group(0).startswith("a"):
            active = value
        elif total is None:
            total = value
    return {"total": total, "active": active}
