"""External regressors (exogenous variables) for the methods that accept them (`XREG_METHODS`).

File format: a CSV file with a `date` column, an optional `series_name` column and one column per regressor:

    date,series_name,price,promo
    2020-01-06,,0,1            <- no series name: applies to every series
    2020-01-06,item_7,2.5,0    <- applies to item_7 only and takes precedence over the common row

A value must exist for every date of each series' training part and of its forecast horizon: the test window of a
test run, or the H dates after the end of the data for a forecast of the future. The regressor values of the horizon
are taken as known in advance (e.g. planned prices, holidays); when they are themselves forecasts, the accuracy of a
test run is optimistic.

Where the file is found: `<data file stem>.xreg.csv` next to the .tsf file (also for uploads), or the path given to
`RunConfig.xreg_path` / `--xreg` on the command line.

Date matching follows the data frequency: monthly, quarterly and yearly data compare calendar periods (any day of the
month/quarter/year names that period); weekly and daily data compare calendar days; sub-daily data compare full
timestamps."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from .seasonality import LOW_FREQUENCIES, timestamps

XREG_METHODS = ("arima_xreg",)
SIDECAR_SUFFIX = ".xreg.csv"
MAX_REGRESSORS = 50
_PERIOD = {"monthly": "M", "quarterly": "Q", "yearly": "Y"}


class XregError(ValueError):
    """A problem with the regressor file or its coverage, explained for the user."""


@dataclass
class XregTable:
    names: list[str]                                  # regressor column names, in file order
    common: pd.DataFrame | None                       # index: date key, columns: names (rows without a series name)
    per_series: dict[str, pd.DataFrame] = field(default_factory=dict)
    source: str | None = None

    def describe(self) -> dict:
        return {"names": list(self.names), "common_rows": 0 if self.common is None else int(len(self.common)),
                "series_specific": len(self.per_series), "source": self.source}


def sidecar_for(tsf_path: str | Path | None) -> Path | None:
    """`<stem>.xreg.csv` next to the data file, when it exists."""
    if not tsf_path:
        return None
    p = Path(tsf_path)
    cand = p.with_name(p.stem + SIDECAR_SUFFIX)
    return cand if cand.is_file() else None


def _key(ts: pd.Series | pd.DatetimeIndex, frequency: str | None):
    """Comparable date keys for the frequency (see the module docstring)."""
    t = pd.DatetimeIndex(pd.to_datetime(ts))
    if frequency in _PERIOD:
        return t.to_period(_PERIOD[frequency]).astype(str)
    if frequency in LOW_FREQUENCIES:
        return t.strftime("%Y-%m-%d %H:%M:%S")
    return t.strftime("%Y-%m-%d")


def read_xreg(path: str | Path, frequency: str | None = None) -> XregTable:
    """Reads and checks a regressor CSV (comma or semicolon separated; decimal point)."""
    path = Path(path)
    try:
        with open(path, encoding="utf-8-sig") as fh:
            first = fh.readline()
        sep = ";" if first.count(";") > first.count(",") else ","
        df = pd.read_csv(path, sep=sep, dtype={"series_name": str}, encoding="utf-8-sig")
    except Exception as exc:  # noqa: BLE001 - a message the user can act on
        raise XregError(f"The regressor file {path.name} could not be read: {exc}") from None
    df.columns = [str(c).strip() for c in df.columns]
    if "date" not in df.columns:
        raise XregError(f"The regressor file {path.name} needs a 'date' column (found: {', '.join(df.columns)}).")
    names = [c for c in df.columns if c not in ("date", "series_name")]
    if not names:
        raise XregError(f"The regressor file {path.name} has no regressor column besides 'date' and 'series_name'.")
    if len(names) > MAX_REGRESSORS:
        raise XregError(f"The regressor file {path.name} has {len(names)} regressors; at most {MAX_REGRESSORS} are accepted.")
    try:
        dates = pd.to_datetime(df["date"])
    except (ValueError, TypeError) as exc:
        raise XregError(f"{path.name}: the 'date' column could not be read as dates ({exc}).") from None
    vals = df[names].apply(pd.to_numeric, errors="coerce")
    bad = vals.isna() & df[names].notna()
    if bad.any().any():
        r, c = np.argwhere(bad.to_numpy())[0]
        raise XregError(f"{path.name}, row {r + 2}, column '{names[c]}': '{df[names[c]].iloc[r]}' is not a number.")
    if not np.isfinite(vals.to_numpy(dtype=np.float64)[vals.notna().to_numpy()]).all():
        raise XregError(f"{path.name}: infinite values are not accepted.")
    keys = pd.Index(_key(dates, frequency))
    series = df["series_name"].fillna("").astype(str).str.strip() if "series_name" in df.columns else pd.Series([""] * len(df))
    out = XregTable(names=names, common=None, source=str(path))
    for s, idx in series.groupby(series).groups.items():
        part = vals.loc[idx].set_index(keys[np.asarray(idx)])
        if part.index.duplicated().any():
            d = part.index[part.index.duplicated()][0]
            who = f"series '{s}'" if s else "the rows without a series name"
            raise XregError(f"{path.name}: the date {d} appears more than once for {who}.")
        if s:
            out.per_series[s] = part
        else:
            out.common = part
    return out


def design(table: XregTable, dataset, names: list[str], lengths: list[int], horizon: int) -> list[np.ndarray]:
    """The regressor matrix of every series: (length + horizon) x k, rows in time order (training part, then horizon).

    `names` and `lengths` are the kept series and their training lengths; `dataset` gives each series' start and the
    frequency. Raises XregError naming the first series and date without a value."""
    attrs = dataset.attrs
    if attrs is None or "start_timestamp" not in attrs.columns or not dataset.frequency:
        raise XregError("External regressors need dated series: the data have no start_timestamp or no frequency.")
    pos = {str(n): i for i, n in enumerate(dataset.series_names)}
    out = []
    for nm, L in zip(names, lengths):
        i = pos[str(nm)]
        ts = timestamps(pd.Timestamp(attrs["start_timestamp"].iloc[i]), int(L) + int(horizon), dataset.frequency)
        keys = pd.Index(_key(ts, dataset.frequency))
        own = table.per_series.get(str(nm))
        frames = [f for f in (own, table.common) if f is not None]
        if not frames:
            raise XregError(f"Series '{nm}' has no regressor values (no common rows and no rows for this series).")
        m = frames[0].reindex(keys)
        for f in frames[1:]:
            m = m.combine_first(f.reindex(keys))
        m = m[table.names]
        if m.isna().any().any():
            r = int(np.argwhere(m.isna().to_numpy())[0][0])
            part = "training part" if r < L else "forecast horizon"
            col = m.columns[m.iloc[r].isna().to_numpy()][0]
            raise XregError(f"Regressor '{col}' has no value for series '{nm}' on {keys[r]} (in the {part}). "
                            "The file must cover every training date and the forecast horizon.")
        out.append(m.to_numpy(dtype=np.float64))
    return out
