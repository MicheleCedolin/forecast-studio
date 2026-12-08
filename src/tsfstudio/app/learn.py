"""The texts of the Learn tab (both editions): methods, measures, series features and references.

Everything comes from the interface's registry (models_info.py), so the browser page (web/learn.json, written by
tools/build_web_learn.py) and the desktop application (GET /api/learn) describe a method, a measure and a reference in the
same words. `build_learn` takes the ids of the methods to list: the browser page lists the C++ engine's local methods (what
its WebAssembly build runs), the desktop app the methods that an engine of the running installation offers.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable

from . import models_info as MI
from ..metrics import ALL_METRICS, DEFAULT_METRICS

# The series features the page computes (tsfstudio.features: basic_features, catch22, tsfeatures) and the map drawn from
# them ("Series features", the desktop application's term). The basic texts follow basic_features' definitions; the catch22
# texts are the short descriptions of the catch22 documentation (feature overview table), matched to the names of the
# Rcatch22 0.1.13 code that tsfcore runs.
BASIC_TEXT = {
    "length": "Number of observations (missing values not counted).",
    "mean": "Mean of the series.",
    "sd": "Standard deviation of the series (divisor n − 1).",
    "cv": "Coefficient of variation: standard deviation divided by the absolute mean. Undefined when the mean is 0.",
    "min": "Smallest value.",
    "max": "Largest value.",
    "zero_share": "Share of observations that are exactly 0.",
    "adi": "Average demand interval: number of observations divided by the number of non-zero observations. 1 means demand in "
           "every period; larger values mean rarer demand.",
    "cv2": "Squared coefficient of variation of the non-zero values: how much the size of the demand varies when there is demand.",
    "boxcox_lambda": "Box-Cox transformation parameter chosen by Guerrero's method between −1 and 2 (as forecast::BoxCox.lambda in R): "
                     "near 1 the series needs no transformation, near 0 a logarithm stabilises its variance.",
}
CATCH22_TEXT = {
    "DN_HistogramMode_5": "5-bin histogram mode.",
    "DN_HistogramMode_10": "10-bin histogram mode.",
    "CO_f1ecac": "First 1/e crossing of the autocorrelation function.",
    "CO_FirstMin_ac": "First minimum of the autocorrelation function.",
    "CO_HistogramAMI_even_2_5": "Histogram-based automutual information (lag 2, 5 bins).",
    "CO_trev_1_num": "Time reversibility.",
    "MD_hrv_classic_pnn40": "Proportion of high incremental changes in the series.",
    "SB_BinaryStats_mean_longstretch1": "Longest stretch of above-mean values.",
    "SB_TransitionMatrix_3ac_sumdiagcov": "Transition matrix column variance (series coarse-grained to three symbols).",
    "PD_PeriodicityWang_th0_01": "Wang's periodicity metric.",
    "CO_Embed2_Dist_tau_d_expfit_meandiff": "Goodness of exponential fit to the embedding distance distribution.",
    "IN_AutoMutualInfoStats_40_gaussian_fmmi": "First minimum of the automutual information function.",
    "FC_LocalSimple_mean1_tauresrat": "Change in autocorrelation timescale after incremental differencing.",
    "DN_OutlierInclude_p_001_mdrmd": "Positive outlier timing.",
    "DN_OutlierInclude_n_001_mdrmd": "Negative outlier timing.",
    "SP_Summaries_welch_rect_area_5_1": "Power in the lowest 20% of frequencies.",
    "SB_BinaryStats_diff_longstretch0": "Longest stretch of non-increasing values.",
    "SB_MotifThree_quantile_hh": "Entropy of successive pairs in the symbolized series.",
    "SC_FluctAnal_2_rsrangefit_50_1_logi_prop_r1": "Rescaled range fluctuation analysis (low-scale scaling).",
    "SC_FluctAnal_2_dfa_50_1_2_logi_prop_r1": "Detrended fluctuation analysis (low-scale scaling).",
    "SP_Summaries_welch_rect_centroid": "Centroid frequency of the power spectrum (the frequency that splits its power in half).",
    "FC_LocalSimple_mean3_stderr": "Error of a 3-point rolling mean forecast.",
}
# The tsfeatures set (tsfstudio.tsfeat, tsfcore's tsfeat.cpp), by the name of the column. The texts follow the
# definitions in tsfeat.py and the documentation of the R package; a name ending in a number (seasonal_strength2) is
# the same quantity for the second seasonal period of a series with several.
TSFEATURES_TEXT = {
    "mean": "Mean of the series (shown as tsf_mean next to the descriptive mean; the two are equal).",
    "var": "Variance of the series (divisor n − 1). All the following characteristics are computed on the series scaled to mean 0 and "
           "standard deviation 1.",
    "max_kl_shift, time_kl_shift": "Largest change in the distribution of the values between two consecutive windows (Kullback-Leibler "
                                   "divergence of kernel density estimates), and where in the series it occurs. The window is one "
                                   "seasonal period long, or 10 observations for non-seasonal data.",
    "max_level_shift, time_level_shift": "Largest change in the mean between two consecutive windows, and where it occurs.",
    "max_var_shift, time_var_shift": "Largest change in the variance between two consecutive windows, and where it occurs.",
    "x_acf1, x_acf10": "First autocorrelation of the series, and the sum of squares of its first ten autocorrelations.",
    "diff1_acf1, diff1_acf10, diff2_acf1, diff2_acf10": "The same two numbers for the differenced and the twice-differenced series.",
    "seas_acf1": "Autocorrelation at the first seasonal lag (seasonal data only).",
    "ARCH.LM": "R² of a regression of the squared, mean-corrected series on its 12 previous values: how far the size of the "
               "fluctuations depends on recent ones (Engle's test statistic for ARCH effects). For a series whose last values are all "
               "equal the regression fits exactly and the value carries no information.",
    "crossing_points": "Number of times the series crosses its median.",
    "entropy": "Spectral entropy (0 to 1): close to 0 for a series dominated by trend or seasonality, close to 1 for one that "
               "resembles noise. A measure of how forecastable the series is.",
    "flat_spots": "Longest run of consecutive observations in the same tenth of the range of the series.",
    "alpha, beta": "Smoothing parameters of Holt's linear trend method fitted to the series (level and trend).",
    "hurst": "Hurst exponent, from the fractional differencing order of a fitted long-memory model (d + 0.5): above 0.5 for a series "
             "with long memory.",
    "lumpiness": "Variance of the variances of consecutive, non-overlapping windows: how unevenly the variability is spread.",
    "stability": "Variance of the means of the same windows: how much the level moves.",
    "nonlinearity": "Statistic of Teräsvirta's neural-network test for nonlinearity, scaled; large for series that a linear "
                    "autoregression describes poorly.",
    "x_pacf5, diff1x_pacf5, diff2x_pacf5": "Sum of squares of the first five partial autocorrelations of the series, of the differenced "
                                           "and of the twice-differenced series.",
    "seas_pacf": "Partial autocorrelation at the first seasonal lag (seasonal data only).",
    "unitroot_kpss": "KPSS statistic for the hypothesis that the series is stationary around a level; large values point to a unit root.",
    "unitroot_pp": "Phillips-Perron statistic for the hypothesis of a unit root; strongly negative values point to stationarity.",
    "nperiods, seasonal_period": "Number of seasonal periods of the data and their lengths (the same for every series of a file).",
    "trend": "Strength of the trend (0 to 1) in an STL decomposition: 1 − variance of the remainder / variance of the deseasonalised "
             "series.",
    "seasonal_strength": "Strength of the seasonality (0 to 1) in the same decomposition: 1 − variance of the remainder / variance "
                         "of the detrended series (seasonal data only).",
    "spike": "Variance of the leave-one-out variances of the remainder: large when a few observations are far from the rest.",
    "linearity, curvature": "Coefficients of the linear and the quadratic term when an orthogonal quadratic is fitted to the trend "
                            "component.",
    "e_acf1, e_acf10": "First autocorrelation of the remainder, and the sum of squares of its first ten autocorrelations.",
    "peak, trough": "Position within the seasonal cycle of the largest and of the smallest seasonal effect (seasonal data only).",
}
CLASS_TEXT = [
    ("smooth", "Demand in most periods, sizes that vary little (ADI below 1.32, CV² below 0.49)."),
    ("intermittent", "Demand in few periods, sizes that vary little (ADI 1.32 or more, CV² below 0.49)."),
    ("erratic", "Demand in most periods, sizes that vary a lot (ADI below 1.32, CV² 0.49 or more)."),
    ("lumpy", "Demand in few periods, sizes that vary a lot (ADI 1.32 or more, CV² 0.49 or more)."),
]
MAP_TEXT = [
    "The map is a principal component analysis (PCA) of the features. Each feature is first standardised (mean 0, "
    "standard deviation 1), so that none dominates because of its unit; this is a PCA on the correlation matrix. A feature "
    "that is constant, or missing for more than half of the series, is left out; other missing values are replaced by the median.",
    "The first component (PC1) is the direction along which the series differ most, PC2 the next one that is unrelated to it, and "
    "so on. The percentage next to each axis is the share of the total variation it shows; when PC1 and PC2 together show a small "
    "share, the flat picture hides much of the difference between series.",
    "Each point is one series. Two points close together are series with similar features; the distance to the centre says "
    "how unusual a series is. The arrows (loadings) show which features pull the points in which direction: a series far "
    "along an arrow has a high value of that feature. The sign of a component has no meaning of its own.",
    "Colouring the map by the error of a run shows where on the map a method does well or badly, that is, for which kind of "
    "series. This is the idea of the instance space of Kang, Hyndman and Smith-Miles (2017).",
]


def cpp_settings(mid: str) -> dict:
    """The settings of a method that the C++ engine accepts, for the browser page (`extra` of build_learn): the same
    schema as the desktop application's settings step."""
    keep = ("key", "label", "kind", "default", "help", "min", "max", "step", "choices", "placeholder", "typical")
    return {"params": [{k: p[k] for k in keep} for p in MI.MODELS[mid]["params"] if "cpp" in p["engines"]]}


def build_learn(model_ids: Iterable[str], extra: Callable[[str], dict] | None = None) -> dict:
    """The Learn content for the methods in `model_ids` (registry order), every measure and the series features.
    `extra(mid)` may add fields to a method's entry (the desktop app adds its engines)."""
    wanted = set(model_ids)
    used_refs: list[str] = []

    def refs(keys) -> list[str]:
        for k in keys:
            if k not in used_refs:
                used_refs.append(k)
        return list(keys)

    groups = [{"id": g, "name": name, "text": text} for g, name, text in MI.GROUPS]
    models = []
    for mid, m in MI.MODELS.items():
        if mid not in wanted:
            continue
        item = {"id": mid, "name": m["name"], "group": m["group"], "summary": m["summary"], "how": m["how"],
                "use": m["use"], "caution": m["caution"], "refs": refs(m.get("refs", []))}
        if extra is not None:
            item.update(extra(mid))
        models.append(item)
    metrics = []
    for key in ALL_METRICS:
        info = MI.METRICS_INFO[key]
        metrics.append({"id": key, "name": info["name"], "unit": info["unit"], "text": info["text"], "caution": info["caution"],
                        "default": key in DEFAULT_METRICS})
    metric_refs = refs(MI.METRIC_REFS)
    from .. import features as F
    missing = [c for c in F.CATCH22_NAMES if c not in CATCH22_TEXT] + [c for c in F.BASIC_NAMES if c != "demand_class" and c not in BASIC_TEXT]
    if missing:
        raise ValueError(f"No description for: {missing}")
    characteristics = {
        "basic": [{"id": c, "text": BASIC_TEXT[c]} for c in F.BASIC_NAMES if c != "demand_class"],
        "basic_refs": refs(["guerrero1993", "hyndman2008"]),
        "classes": [{"id": c, "text": t} for c, t in CLASS_TEXT],
        "class_refs": refs(["syntetos2005cat"]),
        "catch22": [{"id": c, "text": CATCH22_TEXT[c]} for c in F.CATCH22_NAMES],
        "catch22_refs": refs(["lubba2019"]),
        "tsfeatures": [{"id": c, "text": t} for c, t in TSFEATURES_TEXT.items()],
        "tsfeatures_refs": refs(["tsfeatures2023", "hyndman2015", "wang2006", "kang2017", "cleveland1990"]),
        "map": MAP_TEXT,
        "map_refs": refs(["jolliffe2016", "kang2017"]),
    }
    refs(["godahewa2021"])
    references = {k: MI.REFS[k] for k in used_refs}
    out = {"groups": [g for g in groups if any(m["group"] == g["id"] for m in models)], "models": models, "metrics": metrics,
           "metric_refs": metric_refs, "characteristics": characteristics, "references": references}
    return out
