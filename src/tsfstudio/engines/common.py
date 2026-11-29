"""Method groups shared by the runner, the command line and the interface."""
from __future__ import annotations

# Intermittent-demand methods: they forecast a flat demand rate, which rounding to integers can turn into 0 (runner.py
# warns about it), and the environment check (`doctor`) runs them on sparse series.
INTERMITTENT = ("croston_classic", "croston_sba", "croston_optimized", "tsb", "adida", "imapa")
