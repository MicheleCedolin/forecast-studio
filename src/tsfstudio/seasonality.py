"""Frequency, seasonality and timestamp rules.

The values are taken one to one from the study's R code (`SEASONALITY_VALS`, `FREQUENCIES`, `FREQ_MAP` in
experiments/fixed_horizon_functions.R and utils/data_loader.R); they are the definitions of the Monash
TSForecasting repository.
"""
from __future__ import annotations

from typing import Sequence

import numpy as np
import pandas as pd

# The order matters (the same as R's FREQUENCIES): sub-daily frequencies first, then the others
FREQUENCIES: tuple[str, ...] = (
    "4_seconds", "minutely", "10_minutes", "15_minutes", "half_hourly", "hourly",
    "daily", "weekly", "monthly", "quarterly", "yearly",
)
LOW_FREQUENCIES: tuple[str, ...] = FREQUENCIES[:6]   # timestamps include the time of day
HIGH_FREQUENCIES: tuple[str, ...] = FREQUENCIES[6:]  # date only

# R: SEASONALITY_VALS (seasonality per frequency; multiple seasonality below daily)
SEASONALITY_MAP: dict[str, tuple[float, ...]] = {
    "4_seconds": (21600.0, 151200.0, 7889400.0),
    "minutely": (1440.0, 10080.0, 525960.0),
    "10_minutes": (144.0, 1008.0, 52596.0),
    "15_minutes": (96.0, 672.0, 35064.0),
    "half_hourly": (48.0, 336.0, 17532.0),
    "hourly": (24.0, 168.0, 8766.0),
    "daily": (7.0,),
    "weekly": (365.25 / 7,),
    "monthly": (12.0,),
    "quarterly": (4.0,),
    "yearly": (1.0,),
}

# R: FREQ_MAP -> the pandas counterpart. A week is exactly 7 days (R's "1 week"); pandas "W" is not used because
# it anchors to Sunday.
# Positional value + explicit unit: the keyword form (`pd.Timedelta(minutes=1)`) goes through NumPy's deprecated
# 'generic' timedelta unit inside pandas 2.3 with NumPy >= 2.5 and will raise once NumPy removes it.
_STEP: dict[str, object] = {
    "4_seconds": pd.Timedelta(4, unit="s"),
    "minutely": pd.Timedelta(1, unit="m"),
    "10_minutes": pd.Timedelta(10, unit="m"),
    "15_minutes": pd.Timedelta(15, unit="m"),
    "half_hourly": pd.Timedelta(30, unit="m"),
    "hourly": pd.Timedelta(1, unit="h"),
    "daily": pd.Timedelta(1, unit="D"),
    "weekly": pd.Timedelta(7, unit="D"),
    "monthly": pd.DateOffset(months=1),
    "quarterly": pd.DateOffset(months=3),
    "yearly": pd.DateOffset(years=1),
}


def seasonality_for(frequency: str | None) -> tuple[float, ...]:
    """Seasonality list from the frequency; 1 when there is no frequency, as in the R code."""
    if frequency is None:
        return (1.0,)
    try:
        return SEASONALITY_MAP[frequency]
    except KeyError as exc:
        raise ValueError(f"Invalid frequency: {frequency!r}. Valid values: {', '.join(FREQUENCIES)}") from exc


def primary_period(seasonality: Sequence[float] | float) -> int:
    """The lag of the MASE scale: `min(seasonality)` truncated to an integer (R's `diff(lag=)` truncates a
    fractional lag through `seq_len`; e.g. 365.25/7 = 52.18 -> 52). At least 1."""
    vals = [float(seasonality)] if np.ndim(seasonality) == 0 else [float(s) for s in seasonality]
    return max(1, int(min(vals)))


def timestamps(start: pd.Timestamp, n: int, frequency: str) -> pd.DatetimeIndex:
    """n timestamps from `start` (R: seq(start, length.out = n, by = FREQ_MAP[[f]]))."""
    step = _STEP[frequency]
    start = pd.Timestamp(start)
    if isinstance(step, pd.DateOffset):
        # Month/quarter/year: k steps from the start (on a month-end overflow pandas clips the day)
        return pd.DatetimeIndex([start + k * step for k in range(n)])
    return pd.date_range(start=start, periods=n, freq=step)


def has_time_of_day(frequency: str) -> bool:
    return frequency in LOW_FREQUENCIES
