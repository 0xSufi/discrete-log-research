"""Small-sample statistics for operation counts (no SciPy dependency)."""
from __future__ import annotations

import math
import statistics

# two-sided 95% Student-t quantiles for df = 1..30
_T95 = [12.706, 4.303, 3.182, 2.776, 2.571, 2.447, 2.365, 2.306, 2.262, 2.228, 2.201, 2.179, 2.160,
        2.145, 2.131, 2.120, 2.110, 2.101, 2.093, 2.086, 2.080, 2.074, 2.069, 2.064, 2.060, 2.056,
        2.052, 2.048, 2.045, 2.042]


def t95(df: float) -> float:
    if df >= 30:
        return 1.96 + 2.4 / df  # within 0.01 of the exact quantile for df >= 30
    return _T95[max(1, int(math.floor(df))) - 1]


def mean_ci(values: list[float]) -> tuple[float, float, float]:
    mean = statistics.fmean(values)
    if len(values) < 2:
        return mean, mean, mean
    half = t95(len(values) - 1) * statistics.stdev(values) / math.sqrt(len(values))
    return mean, mean - half, mean + half


def ratio_ci(parent: list[float], candidate: list[float]) -> dict:
    """95% CI for mean(parent)/mean(candidate) (delta method on the log ratio, Welch df)."""
    mp, mc = statistics.fmean(parent), statistics.fmean(candidate)
    vp = statistics.variance(parent) / len(parent) if len(parent) > 1 else 0.0
    vc = statistics.variance(candidate) / len(candidate) if len(candidate) > 1 else 0.0
    ratio = mp / mc
    se_log = math.sqrt(vp / mp**2 + vc / mc**2)
    if vp + vc > 0:
        df = (vp + vc) ** 2 / ((vp**2 / (len(parent) - 1) if len(parent) > 1 else 0)
                                + (vc**2 / (len(candidate) - 1) if len(candidate) > 1 else 0) or 1e-300)
    else:
        df = 1e9
    t = t95(df)
    return {"ratio": ratio, "ci_low": ratio * math.exp(-t * se_log), "ci_high": ratio * math.exp(t * se_log),
            "welch_df": df, "parent_mean_ops": mp, "candidate_mean_ops": mc}
