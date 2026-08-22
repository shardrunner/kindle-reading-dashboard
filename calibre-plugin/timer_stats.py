"""Reading timer statistics derivation from KRDS timer.model and book.info.store.

Calculates reading time, WPM, primary cluster variance, standard deviation, outliers, and samples.
"""
import math
from typing import Any, Dict, List, Optional


def _flatten_numbers(items: Any) -> List[float]:
    """Recursively flatten nested lists/tuples of numeric samples."""
    res = []
    if isinstance(items, (list, tuple)):
        for item in items:
            if isinstance(item, (list, tuple)):
                res.extend(_flatten_numbers(item))
            elif isinstance(item, (int, float)):
                res.append(round(float(item), 1))
    elif isinstance(items, (int, float)):
        res.append(round(float(items), 1))
    return res


def compute_timer_stats(tm: Optional[Dict[str, Any]], bi: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Derive comprehensive reading statistics including speed distribution, variance, std dev, and outliers.

    Note on Gaussian Mixture Model:
    KRDS timer.average.calculator stores up to 3 normal distributions (Gaussian clusters):
    - Cluster 0: Primary focused reading speed
    - Cluster 1: Skimming / fast reading
    - Cluster 2: Rapid page turning / search
    The true reading speed and reading consistency variance/std_dev come from Cluster 0.
    """
    out: Dict[str, Any] = {}
    if not isinstance(tm, dict):
        return out

    tt = tm.get("totalTime") or 0
    tw = tm.get("totalWords") or 0
    tp = tm.get("totalPercent") or 0.0

    mins = tt / 60000.0
    out["minutes"] = round(mins, 1)
    out["hours"] = round(mins / 60.0, 2)
    out["words_read"] = tw
    out["percent_read"] = round(tp * 100, 1)
    out["wpm_overall"] = round(tw / mins) if mins else 0

    ac = tm.get("averageCalculator") or {}
    dists = ac.get("normalDistributions") or []

    # Primary reading cluster is dists[0]
    if dists and isinstance(dists[0], dict) and dists[0].get("count", 0) > 0:
        c0 = dists[0]["count"]
        s0 = dists[0].get("sum", 0.0)
        ss0 = dists[0].get("sumOfSquares", 0.0)
        mean0 = s0 / c0
        var0 = max(0.0, (ss0 / c0) - (mean0 ** 2))
        out["wpm_reading"] = round(mean0)
        out["speed_samples"] = c0
        out["wpm_variance"] = round(var0, 2)
        out["wpm_std_dev"] = round(math.sqrt(var0), 2)
    else:
        out["wpm_reading"] = out["wpm_overall"]
        out["speed_samples"] = 0
        out["wpm_variance"] = 0.0
        out["wpm_std_dev"] = 0.0

    # Outliers (fast page flipping or reading pauses)
    raw_outliers = ac.get("outliers") or []
    flat_outliers = _flatten_numbers(raw_outliers)
    out["outliers_count"] = len(flat_outliers)
    out["outliers"] = flat_outliers

    # Sample counts
    s1 = _flatten_numbers(tm.get("samples1") or [])
    s2 = _flatten_numbers(tm.get("samples2") or [])
    out["samples_recorded"] = len(s1) + len(s2)

    if isinstance(bi, dict):
        out["book_words"] = bi.get("numberOfWords", 0)

    return out
