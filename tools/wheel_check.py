"""Check of an installed tsfstudio (used by .github/workflows/wheels.yml after installing a wheel into a fresh
environment): the native library loads, and a forecast of a small series has the expected value.

    python tools/wheel_check.py
"""
import sys
import tempfile
from pathlib import Path

import tsfstudio
from tsfstudio.runner import RunConfig, run
from tsfstudio.tsf import read_tsf

TSF = """@relation check
@attribute series_name string
@attribute start_timestamp date
@frequency monthly
@horizon 6
@missing false
@equallength true
@data
"""


def main() -> int:
    rows = []
    for k in range(3):
        y = [100 + 10 * k + 2 * t + (15 if t % 12 in (5, 6) else 0) for t in range(72)]
        rows.append(f"T{k + 1}:2015-01-01 00-00-00:" + ",".join(str(v) for v in y))
    with tempfile.TemporaryDirectory() as tmp:
        f = Path(tmp) / "check.tsf"
        f.write_text(TSF + "\n".join(rows) + "\n", encoding="utf-8")
        res = run(read_tsf(str(f)), RunConfig(method="snaive", output_dir=str(Path(tmp) / "runs")))
        ets = run(read_tsf(str(f)), RunConfig(method="ets", output_dir=str(Path(tmp) / "runs")))
    mase = float(res.summary.set_index("Metric").loc["MASE", "Mean"])
    print(f"tsfstudio {tsfstudio.__version__}: snaive MASE {mase:.4f}, ets MASE "
          f"{float(ets.summary.set_index('Metric').loc['MASE', 'Mean']):.4f}, fallbacks {res.fallbacks}")
    # seasonal naive on a series with a linear trend of 2 per month: every error is 24, and so is the scale
    return 0 if abs(mase - 1.0) < 1e-12 else 1


if __name__ == "__main__":
    sys.exit(main())
