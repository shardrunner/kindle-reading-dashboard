"""Reading timer statistics derivation from KRDS timer.model and book.info.store.

Calculates reading time, WPM, variance, standard deviation, outliers, and samples.
"""
import math
from typing import Any, Dict, Optional


def compute_timer_stats(tm: Optional[Dict[str, Any]], bi: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Derive comprehensive reading statistics including speed distribution, variance, std dev, and outliers."""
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

    s = sum(d.get("sum", 0.0) for d in dists if isinstance(d, dict))
    n = sum(d.get("count", 0) for d in dists if isinstance(d, dict))
    ss = sum(d.get("sumOfSquares", 0.0) for d in dists if isinstance(d, dict))

    if n > 0:
        mean_wpm = s / n
        out["wpm_reading"] = round(mean_wpm)
        out["speed_samples"] = n

        variance = (ss / n) - (mean_wpm ** 2)
        variance = max(0.0, variance)
        out["wpm_variance"] = round(variance, 2)
        out["wpm_std_dev"] = round(math.sqrt(variance), 2)
    else:
        out["wpm_reading"] = out["wpm_overall"]
        out["speed_samples"] = 0
        out["wpm_variance"] = 0.0
        out["wpm_std_dev"] = 0.0

    # Outliers (fast page flipping or reading pauses)
    raw_outliers = ac.get("outliers") or []
    if isinstance(raw_outliers, list):
        out["outliers_count"] = len(raw_outliers)
        out["outliers"] = [round(float(x), 1) for x in raw_outliers if isinstance(x, (int, float))]
    else:
        out["outliers_count"] = 0
        out["outliers"] = []

    # Sample counts
    s1 = tm.get("samples1") or []
    s2 = tm.get("samples2") or []
    out["samples_recorded"] = (len(s1) if isinstance(s1, list) else 0) + (len(s2) if isinstance(s2, list) else 0)

    if isinstance(bi, dict):
        out["book_words"] = bi.get("numberOfWords", 0)

    return out
