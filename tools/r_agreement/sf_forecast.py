"""Reference forecasts from StatsForecast for the methods of tsfcore that follow a StatsForecast model.

    python sf_forecast.py <prepared folder> <method> <output folder>

Input : the folder written by `agree.py prepare` (train.bin, lengths.txt, names.txt, spec.txt).
Output: forecasts.csv (series_name, h1..hH, 17 significant digits), fallbacks.csv, worker.txt (versions, counts);
        the same files as ref_forecast.R writes, so that `agree.py compare` reads either.

Every model is a call of an existing StatsForecast class; nothing is implemented here. The calls and their arguments
are those of the Python engine of Forecast Studio's full edition (branch python-edition,
src/tsfstudio/engines/py_sf.py):

    window_average           WindowAverage(window_size=4)
    seasonal_window_average  SeasonalWindowAverage(season_length=m, window_size=2); m = 1 when the series is shorter
                             than two periods
    mstl                     MSTL(season_length=<periods with at least two cycles of data>), StatsForecast's default
                             trend forecaster. tsfcore forecasts the trend with its port of R's ets(), so the two are
                             the same method with two implementations of ETS.
"""
from __future__ import annotations

import math
import sys
import time
from pathlib import Path

import numpy as np


def main() -> None:
    if len(sys.argv) < 4:
        raise SystemExit("usage: sf_forecast.py <prepared folder> <method> <output folder>")
    t0 = time.time()
    prep, method, out = Path(sys.argv[1]), sys.argv[2], Path(sys.argv[3])
    import statsforecast
    import statsforecast.models as SM

    spec = dict(line.split("=", 1) for line in (prep / "spec.txt").read_text(encoding="utf-8").splitlines() if "=" in line)
    H = int(spec["horizon"])
    periods = [float(x) for x in spec["seasonality"].split(",")]
    m = max(1, int(math.floor(max(periods))))                    # frame frequency of forecast::msts
    lengths = [int(x) for x in (prep / "lengths.txt").read_text(encoding="utf-8").split()]
    names = (prep / "names.txt").read_text(encoding="utf-8").splitlines()
    values = np.fromfile(prep / "train.bin", dtype="<f8")
    if len(values) != sum(lengths):
        raise SystemExit("train.bin does not have the length given by lengths.txt")

    def model(n: int):
        if method == "window_average":
            return SM.WindowAverage(window_size=4)
        if method == "seasonal_window_average":
            return SM.SeasonalWindowAverage(season_length=m if (m > 1 and n >= 2 * m) else 1, window_size=2)
        if method == "mstl":
            per = [p for p in sorted({int(round(p)) for p in periods}) if p >= 2 and 2 * p <= n]
            if not per:
                raise ValueError("no seasonal period with at least two cycles of data")
            return SM.MSTL(season_length=per if len(per) > 1 else per[0])
        if method == "ets":          # not a reference: the other implementation of ETS, for the accuracy comparison
            return SM.AutoETS(season_length=m if (1 < m <= 24 and n >= 2 * m) else 1, model="ZZZ")
        raise SystemExit(f"method '{method}' has no StatsForecast reference in this script")

    rows, bad, pos = [], [], 0
    for name, n in zip(names, lengths):
        y = np.ascontiguousarray(values[pos:pos + n])
        pos += n
        try:
            f = np.asarray(model(n).forecast(y=y, h=H)["mean"], dtype=float).reshape(-1)
            if len(f) != H or not np.all(np.isfinite(f)):
                raise ValueError("forecast not finite")
            rows.append((name, f))
        except Exception as exc:  # noqa: BLE001  (a series the library cannot forecast is reported, not hidden)
            bad.append((name, str(exc).replace(",", " ").replace("\n", " ")[:300]))

    out.mkdir(parents=True, exist_ok=True)
    with open(out / "forecasts.csv", "w", encoding="utf-8", newline="\n") as fh:
        fh.write("series_name," + ",".join(f"h{i + 1}" for i in range(H)) + "\n")
        for name, f in rows:
            fh.write(name + "," + ",".join(f"{v:.17g}" for v in f) + "\n")
    with open(out / "fallbacks.csv", "w", encoding="utf-8", newline="\n") as fh:
        fh.write("series_name,message\n")
        for name, msg in bad:
            fh.write(f"{name},{msg}\n")
    (out / "worker.txt").write_text("\n".join([
        f"method={method}", f"n_series={len(names)}", f"n_done={len(names)}", f"n_forecast={len(rows)}",
        f"n_no_forecast={len(bad)}", "complete=yes", f"seconds={time.time() - t0:.1f}", "cores=1",
        "reference=StatsForecast", f"statsforecast={statsforecast.__version__}", f"numpy={np.__version__}",
        f"python={sys.version.split()[0]}"]) + "\n", encoding="utf-8")
    print(f"{method}: {len(names)} series, {len(rows)} with a forecast, {time.time() - t0:.0f} s")


if __name__ == "__main__":
    main()
