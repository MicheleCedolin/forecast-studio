"""Engine interface: the C++, Python, R and baseline engines share one contract."""
from __future__ import annotations

import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Callable, Literal

import numpy as np

Task = Literal["local", "global"]
ProgressFn = Callable[[str, int, int], None]  # (stage, done, total)


class EngineError(RuntimeError):
    """An error while the engine runs (details in the message)."""


class EngineCancelled(EngineError):
    """The user cancelled the job."""


@dataclass
class EngineJob:
    task: Task
    method: str
    train: list[np.ndarray]                 # training series (no NaN)
    horizon: int                            # largest horizon
    seasonality: tuple[float, ...]
    horizons: list[int] | None = None       # horizon per series (all `horizon` if None)
    integer_conversion: bool = False
    lag: int | None = None                  # global models only
    params: dict = field(default_factory=dict)
    seed: int = 1
    workers: int = 1
    xreg: list[np.ndarray] | None = None    # external regressors per series: (len(train[i]) + horizon) x k (tsfstudio.xreg)
    xreg_names: tuple[str, ...] = ()

    def validate(self) -> None:
        if not self.train:
            raise EngineError("There are no training series.")
        if self.horizon < 1:
            raise EngineError("The horizon must be at least 1.")
        if self.horizons is not None and len(self.horizons) != len(self.train):
            raise EngineError("The length of horizons does not match the number of series.")
        if self.task == "global" and (self.lag is None or self.lag < 1):
            raise EngineError("Global models require lag >= 1.")
        for i, s in enumerate(self.train):
            if len(s) == 0:
                raise EngineError(f"Series {i} is empty.")
        if self.xreg is not None:
            if len(self.xreg) != len(self.train):
                raise EngineError("The number of regressor matrices does not match the number of series.")
            for i, (s, x) in enumerate(zip(self.train, self.xreg)):
                if x.ndim != 2 or x.shape[0] != len(s) + self.horizon or x.shape[1] != len(self.xreg_names):
                    raise EngineError(f"Series {i}: the regressor matrix has shape {x.shape}, expected "
                                      f"({len(s) + self.horizon}, {len(self.xreg_names)}).")


@dataclass
class EngineResult:
    forecasts: np.ndarray                   # (n_series, horizon); NaN on the right for series with a shorter horizon
    elapsed_sec: float
    fallbacks: list[dict] = field(default_factory=list)   # {"index": int, "message": str}
    na_replaced: int = 0                    # number of forecasts set from NA to 0 (original behaviour)
    versions: dict = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


class Engine(ABC):
    name: str = "engine"
    LOCAL_METHODS: tuple[str, ...] = ()
    GLOBAL_METHODS: tuple[str, ...] = ()

    def methods(self) -> dict[str, tuple[str, ...]]:
        return {"local": self.LOCAL_METHODS, "global": self.GLOBAL_METHODS}

    def supports(self, task: str, method: str) -> bool:
        return method in self.methods().get(task, ())

    @abstractmethod
    def available(self) -> tuple[bool, str]:
        """(available?, description/version)."""

    @abstractmethod
    def run(self, job: EngineJob, progress: ProgressFn | None = None,
            cancel: threading.Event | None = None) -> EngineResult:
        ...
