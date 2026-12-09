from __future__ import annotations

import csv
import io
import math
from datetime import date, datetime
from typing import Any, Sequence

import numpy as np


SIGNATURE_VERSION = "shape-v1"
DEFAULT_CURVE_POINTS = 64


class TimeSeriesInputError(ValueError):
    """Raised for malformed, ambiguous, or unsafe time-series input."""


def _parse_float(value: str) -> float | None:
    try:
        number = float(value.strip())
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _parse_date(value: str) -> date | None:
    raw = value.strip()
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date()
    except ValueError:
        pass
    for fmt in ("%m/%d/%Y", "%d/%m/%Y", "%Y/%m/%d", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def parse_csv_series(csv_text: str, *, max_points: int = 20_000) -> list[float]:
    """Extract one numeric series from a CSV; if dates exist, sort rows by date."""
    if not csv_text.strip():
        raise TimeSeriesInputError("CSV input is empty")
    try:
        dialect = csv.Sniffer().sniff(csv_text[:8192], delimiters=",;\t|")
    except csv.Error:
        dialect = csv.excel
    try:
        rows = [
            row for row in csv.reader(io.StringIO(csv_text), dialect)
            if any(c.strip() for c in row)
        ]
    except csv.Error as exc:
        raise TimeSeriesInputError("CSV input is malformed or contains an oversized field") from exc
    if not rows:
        raise TimeSeriesInputError("CSV input contains no rows")

    first_row = rows[0]
    has_header = any(
        _parse_float(cell) is None and _parse_date(cell) is None for cell in first_row
    )
    header = [cell.strip().lower() for cell in first_row] if has_header else []
    data_rows = rows[1:] if has_header else rows
    if not data_rows:
        raise TimeSeriesInputError("CSV has a header but no data rows")

    date_column = next(
        (i for i, name in enumerate(header) if any(k in name for k in ("date", "time", "timestamp", "period"))),
        None,
    )
    if date_column is None and not has_header:
        first_column_dates = sum(
            1 for row in data_rows if row and _parse_date(row[0]) is not None
        )
        if first_column_dates >= max(2, math.ceil(len(data_rows) * 0.6)):
            date_column = 0
    value_column: int | None = None
    if header:
        preferred = ("value", "values", "y", "measurement", "amount", "price", "count", "index")
        value_column = next(
            (i for i, name in enumerate(header) if name in preferred), None
        )
    if value_column is None:
        numeric_columns = [
            i for i in range(max(len(row) for row in data_rows))
            if any(i < len(row) and _parse_float(row[i]) is not None for row in data_rows)
        ]
        candidates = [i for i in numeric_columns if i != date_column]
        if not candidates:
            raise TimeSeriesInputError("CSV contains no numeric value column")
        value_column = candidates[-1]

    observations: list[tuple[date | None, int, float]] = []
    for row_index, row in enumerate(data_rows):
        if value_column >= len(row):
            continue
        number = _parse_float(row[value_column])
        if number is None:
            continue
        parsed_date = (
            _parse_date(row[date_column])
            if date_column is not None and date_column < len(row)
            else None
        )
        observations.append((parsed_date, row_index, number))

    if observations and all(item[0] is not None for item in observations):
        observations.sort(key=lambda item: (item[0] or date.min, item[1]))
    values = [item[2] for item in observations]
    if len(values) < 2:
        raise TimeSeriesInputError("CSV must contain at least two numeric observations")
    if len(values) > max_points:
        raise TimeSeriesInputError(f"CSV exceeds the {max_points:,}-point limit")
    return values


def build_signature(
    values: Sequence[float], *, source: str = "user_supplied",
    curve_points: int = DEFAULT_CURVE_POINTS,
) -> dict[str, Any]:
    if len(values) < 2:
        raise TimeSeriesInputError("At least two time-series values are required")
    numbers = np.asarray(values, dtype=np.float64)
    if not np.isfinite(numbers).all():
        raise TimeSeriesInputError("Time-series values must be finite numbers")

    mean = float(np.mean(numbers))
    std = float(np.std(numbers))
    if std <= 1e-12:
        z_values = np.zeros_like(numbers)
    else:
        z_values = (numbers - mean) / std
    x = np.linspace(0.0, 1.0, num=len(z_values))
    target_x = np.linspace(0.0, 1.0, num=curve_points)
    curve = np.interp(target_x, x, z_values)

    indices = np.arange(len(numbers), dtype=np.float64)
    raw_slope = float(np.polyfit(indices, numbers, 1)[0])
    scale = std if std > 1e-12 else max(abs(mean), 1.0)
    slope = float((2.0 / math.pi) * math.atan(raw_slope * max(1, len(numbers) - 1) / scale))
    returns = np.diff(z_values)
    volatility_raw = float(np.std(returns)) if len(returns) else 0.0
    volatility = volatility_raw / (1.0 + volatility_raw)

    return {
        "version": SIGNATURE_VERSION,
        "source": source,
        "observation_count": int(len(numbers)),
        "curve": [round(float(value), 8) for value in curve],
        "slope": round(slope, 8),
        "volatility": round(volatility, 8),
        "raw_min": float(np.min(numbers)),
        "raw_max": float(np.max(numbers)),
        "normalization": "z-score after linear resampling to 64 points",
    }


def cosine_similarity(left: Sequence[float], right: Sequence[float]) -> float:
    a = np.asarray(left, dtype=np.float64)
    b = np.asarray(right, dtype=np.float64)
    size = min(len(a), len(b))
    if size == 0:
        return 0.0
    a, b = a[:size], b[:size]
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    cosine = 1.0 if denom <= 1e-12 and np.allclose(a, b) else 0.0 if denom <= 1e-12 else float(np.dot(a, b) / denom)
    return max(0.0, min(1.0, (cosine + 1.0) / 2.0))


def dynamic_time_warping_distance(left: Sequence[float], right: Sequence[float]) -> float:
    """Return the mean absolute DTW alignment cost (lower means closer)."""
    a = np.asarray(left, dtype=np.float64)
    b = np.asarray(right, dtype=np.float64)
    if len(a) == 0 or len(b) == 0:
        return 1.0
    previous = [math.inf] * (len(b) + 1)
    previous[0] = 0.0
    for value_a in a:
        current = [math.inf] * (len(b) + 1)
        for j, value_b in enumerate(b, start=1):
            cost = abs(float(value_a) - float(value_b))
            current[j] = cost + min(current[j - 1], previous[j], previous[j - 1])
        previous = current
    return float(previous[-1] / (len(a) + len(b)))


def compare_signatures(
    current: dict[str, Any], candidate: dict[str, Any] | None
) -> dict[str, float]:
    if not candidate or not candidate.get("curve"):
        return {"similarity": 0.0, "cosine_similarity": 0.0, "dtw_similarity": 0.0}
    cosine = cosine_similarity(current["curve"], candidate["curve"])
    dtw_distance = dynamic_time_warping_distance(current["curve"], candidate["curve"])
    dtw = math.exp(-2.0 * dtw_distance)
    slope = 1.0 - min(1.0, abs(float(current.get("slope", 0)) - float(candidate.get("slope", 0))) / 2.0)
    volatility = 1.0 - min(1.0, abs(float(current.get("volatility", 0)) - float(candidate.get("volatility", 0))))
    score = 0.55 * cosine + 0.30 * dtw + 0.10 * slope + 0.05 * volatility
    return {
        "similarity": max(0.0, min(1.0, score)),
        "cosine_similarity": cosine,
        "dtw_similarity": dtw,
    }
