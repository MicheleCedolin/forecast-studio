"""Golden tests: does the Python engine reproduce the study's OWN R outputs (NN5 weekly + daily, 111 series)?

  * pooled_regression : equal to R `glm` to machine precision (1e-9).
  * ses / theta       : the same algorithm; differences only on series where R's Nelder-Mead cannot leave SES's
                        alpha at the bound (R's SSE is HIGHER). That explanation is tested here too.
  * ets, arima, dhr_arima (statsforecast) : skipped when not installed; otherwise only the DECISION-LEVEL threshold
    is tested (difference of mean SMAPE) and the relative difference reported. These are not R's algorithms one to one.
"""
import pytest

from tsfstudio.engines import PythonEngine
from tsfstudio.engines.py_models import ses_fit
from tsfstudio.golden import compare, load_case

CASES = ["nn5_weekly", "nn5_daily"]


@pytest.fixture(scope="module", params=CASES)
def case(request):
    return load_case(request.param)


@pytest.fixture(scope="module")
def table(case):
    return compare(PythonEngine(), case).set_index("method")


def test_pooled_regression_equals_r_glm(table):
    r = table.loc["pooled_regression"]
    assert r["max_rel"] < 1e-9 and abs(r["dSMAPE_%"]) < 1e-9


@pytest.mark.parametrize("method", ["ses", "theta"])
def test_ses_theta_match_r_except_optimizer_artifacts(table, method):
    r = table.loc[method]
    assert r["median_rel"] < 1e-4                          # same algorithm
    assert r["n_gt_1e-3"] <= 0.08 * r["n_series"]          # deviations on a few series only
    assert abs(r["dSMAPE_%"]) < 1.0 and abs(r["dMASE_%"]) < 1.0   # decision-level effect < 1 % (relative)


def test_ses_deviations_occur_only_at_alpha_lower_bound(case):
    ref = case.forecasts["ses"]
    h = ref.shape[1]
    dev = 0
    for i, y in enumerate(case.train):
        alpha, level = ses_fit(y)
        rel = abs(level - ref[i, 0]) / abs(ref[i, 0])
        if rel > 1e-3:
            dev += 1
            assert alpha <= 1e-3, f"series {i + 1}: alpha={alpha:.4f} is not at the bound but differs from R by {rel:.1e}"
    assert dev <= 0.08 * len(case.train)


@pytest.mark.parametrize("method", ["ets", "arima", "dhr_arima"])
def test_statsforecast_methods_decision_level(case, method):
    eng = PythonEngine()
    if method not in eng.methods()["local"]:
        pytest.skip("statsforecast is not installed")
    if method not in case.forecasts:
        pytest.skip("no R reference for this dataset")
    r = compare(eng, case, methods=[method]).iloc[0]
    print(f"[golden] {case.name}/{method}: median_rel={r['median_rel']:.2e} dSMAPE={r['dSMAPE_%']:.2f}% "
          f"dMASE={r['dMASE_%']:.2f}% yedek={r['fallbacks']}")
    assert r["status"] == "tamam" and r["fallbacks"] <= 0.05 * r["n_series"]
    assert abs(r["dSMAPE_%"]) < 10.0              # mean SMAPE more than 10 % off R: the algorithm difference must be looked into


def test_limit_restricts_to_first_n_series():
    from tsfstudio.engines import PythonEngine
    from tsfstudio.golden import compare, load_case
    df = compare(PythonEngine(), load_case("nn5_weekly"), ["ses"], limit=8)
    assert int(df.iloc[0]["n_series"]) == 8
