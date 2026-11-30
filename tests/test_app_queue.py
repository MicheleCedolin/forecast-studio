"""The run queue of the desktop service: one job at a time; with queue=True later requests wait their turn."""
from __future__ import annotations

import threading
import time

import pytest

from test_app_server import CFG, _make_tsf
from tsfstudio.app.service import AppError, AppService


@pytest.fixture()
def svc(tmp_path, monkeypatch):
    ups = tmp_path / "uploads"
    ups.mkdir()
    _make_tsf(ups / "demo.tsf")
    s = AppService(data_dir=tmp_path / "data", runs_dir=tmp_path / "runs", uploads_dir=ups)
    gates: dict[str, threading.Event] = {}
    order: list[str] = []

    def fake_run_one(job, cfg, entry, ds_id, confirm_long):          # each run waits until the test opens its gate
        order.append(cfg.method)
        gate = gates.setdefault(cfg.method, threading.Event())
        assert gate.wait(10)
        return f"run-{cfg.method}"

    monkeypatch.setattr(s, "_run_one", fake_run_one)
    s.gates, s.order = gates, order
    return s


def _wait_status(s, job_id, status, timeout=10):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if s.job(job_id)["status"] == status:
            return
        time.sleep(0.02)
    raise AssertionError(f"{job_id} did not reach {status}: {s.job(job_id)}")


def _open(s, method):
    s.gates.setdefault(method, threading.Event()).set()


def test_without_queue_a_second_run_is_refused(svc):
    a = svc.start_run({**CFG, "method": "ses"})
    with pytest.raises(AppError) as e:
        svc.start_run({**CFG, "method": "theta"})
    assert e.value.status == 409 and "queue" in str(e.value)
    _open(svc, "ses")
    _wait_status(svc, a["id"], "done")


def test_queued_runs_start_in_order(svc):
    a = svc.start_run({**CFG, "method": "ses"})
    b = svc.start_run({**CFG, "method": "theta"}, queue=True)
    c = svc.start_run({**CFG, "method": "naive"}, queue=True)
    assert (b["status"], b["position"], c["position"]) == ("queued", 1, 2)
    assert [q["id"] for q in svc.queue()] == [b["id"], c["id"]] and svc.system()["queue"][0]["position"] == 1
    for m, j in (("ses", a), ("theta", b), ("naive", c)):
        _open(svc, m)
        _wait_status(svc, j["id"], "done")
    assert svc.order == ["ses", "theta", "naive"] and svc.queue() == []
    assert svc.job(c["id"])["run_id"] == "run-naive"


def test_a_queued_run_can_be_cancelled(svc):
    a = svc.start_run({**CFG, "method": "ses"})
    b = svc.start_run({**CFG, "method": "theta"}, queue=True)
    c = svc.start_run({**CFG, "method": "naive"}, queue=True)
    assert svc.cancel_job(b["id"])["status"] == "cancelled"
    assert [q["id"] for q in svc.queue()] == [c["id"]]
    _open(svc, "ses")
    _open(svc, "naive")
    _wait_status(svc, c["id"], "done")
    assert "theta" not in svc.order


def test_a_failing_run_does_not_stop_the_queue(svc, monkeypatch):
    real = svc._run_one

    def boom_then_real(job, cfg, *a):
        if cfg.method == "ses":
            raise RuntimeError("boom")
        return real(job, cfg, *a)

    monkeypatch.setattr(svc, "_run_one", boom_then_real)
    svc.gates["ses"] = threading.Event()
    a = svc.start_run({**CFG, "method": "ses"})
    b = svc.start_run({**CFG, "method": "theta"}, queue=True)
    _wait_status(svc, a["id"], "error")
    _open(svc, "theta")
    _wait_status(svc, b["id"], "done")
