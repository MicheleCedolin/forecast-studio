"""The one-page run report (app/report.py, GET /api/runs/<id>/report)."""
from __future__ import annotations

from test_app_server import CFG, TOKEN, _make_tsf, _wait, app  # noqa: F401  (fixture; pytest puts tests/ on sys.path)


def _run(C, cfg=CFG):
    st, j = C.call("run", {"config": cfg})
    assert st == 200, j
    done = _wait(C, j["job_id"] if "job_id" in j else j["id"])
    assert done["status"] == "done", done
    return done["run_id"]


def test_report_is_a_self_contained_page(app):
    rid = _run(app)
    st, hdr, body = app.raw("GET", f"/api/runs/{rid}/report?t={TOKEN}")
    assert st == 200 and hdr["Content-Type"].startswith("text/html")
    assert "default-src 'none'" in hdr["Content-Security-Policy"] and hdr["Content-Disposition"].startswith("inline")
    html = body.decode("utf-8")
    assert "<script" not in html and "http://" not in html and "https://" not in html
    assert "ses on upload:demo" in html and "Accuracy" in html and "MASE" in html
    assert html.count("<svg") >= 4 and "(best)" in html and "(worst)" in html
    st, hdr, _ = app.raw("GET", f"/api/runs/{rid}/report?t={TOKEN}&download=1")
    assert hdr["Content-Disposition"].startswith("attachment")


def test_report_escapes_series_names(app, tmp_path):
    from tsfstudio.tsf.writer import write_tsf
    import numpy as np
    ups = app.service.uploads_dir
    vals = [50 + np.arange(40.0) % 7 for _ in range(3)]
    write_tsf(ups / "evil.tsf", relation="evil", attributes=[("series_name", "string")],
              attr_rows=[("<img_src=x_onerror=alert(1)>",), ("b",), ("c",)], values=vals, frequency="monthly", horizon=4,
              missing=False, equal_length=True)
    rid = _run(app, {**CFG, "dataset": "upload:evil"})
    _, _, body = app.raw("GET", f"/api/runs/{rid}/report?t={TOKEN}")
    html = body.decode("utf-8")
    assert "<img_src" not in html and "&lt;img_src" in html


def test_report_needs_the_token(app):
    rid = _run(app)
    st, _, _ = app.raw("GET", f"/api/runs/{rid}/report")
    assert st == 403
