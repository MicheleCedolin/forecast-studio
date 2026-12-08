// Plain C interface of tsfcore (stable across compilers; Python uses it through ctypes).
//
// int tsf_forecast_batch(method, values, offsets, n_series, h, horizons, periods, n_periods, n_threads, out, flags, msg, msg_len)
//   values/offsets : all series concatenated; series i is values[offsets[i] .. offsets[i+1])
//   horizons       : per-series horizon (<= h) or NULL; out is n_series x h, row-major, NaN beyond a series' horizon
//   flags          : per series, 0 = model forecast, 1 = fallback (seasonal naive, or naive) after an error or non-finite output
//   msg            : first fallback reason (truncated to msg_len - 1)
//   method         : a name, or "name?key=value&key=value" for the methods that take settings (PMETHODS below)
//   returns 0 on success, -1 unknown method, -2 bad arguments.
#include <algorithm>
#include <atomic>
#include <cstdint>
#include <cstring>
#include <exception>
#include <limits>
#include <mutex>
#include <string>
#include <thread>

#include "arima.hpp"
#include "autoarima.hpp"
#include "basic.hpp"
#include "ets.hpp"
#include "intermittent.hpp"
#include "theta_sf.hpp"
#include "ces_sf.hpp"
#include "mstl_sf.hpp"
#include "mfles_sf.hpp"
#include "tbats.hpp"
#include "global.hpp"
#include "catboost_bridge.hpp"
#include "lightgbm_bridge.hpp"
#include "stlf.hpp"
#include "bagged.hpp"
#include "loess.hpp"
#include "temporal.hpp"
#include "rstats.hpp"
#include "simple_sf.hpp"
#include "catch22/catch22.h"
#include "fracdiff.hpp"
#include "lapack_svd.hpp"
#include "supsmu.hpp"
#include "tslm.hpp"
#include "struct_ts.hpp"
#include "dshw.hpp"
#include "nnetar.hpp"

#if defined(_WIN32)
#define TSF_API extern "C" __declspec(dllexport)
#else
#define TSF_API extern "C" __attribute__((visibility("default")))
#endif

namespace {

using tsf::Vec;
using Fn = Vec (*)(const Vec&, int, int, const Vec&);   // (y, h, m = floor(max period), periods)

Vec m_naive(const Vec& y, int h, int, const Vec&) { return tsf::naive(y, h); }
Vec m_snaive(const Vec& y, int h, int m, const Vec&) { return tsf::snaive(y, h, m); }
Vec m_drift(const Vec& y, int h, int, const Vec&) { return tsf::drift(y, h); }
Vec m_ses(const Vec& y, int h, int, const Vec&) { return tsf::ses_forecast(y, h); }
Vec m_theta(const Vec& y, int h, int m, const Vec&) { return tsf::theta_forecast(y, h, m); }
Vec m_naive2(const Vec& y, int h, int m, const Vec&) { return tsf::naive2(y, h, m); }
Vec m_comb(const Vec& y, int h, int m, const Vec&) { return tsf::comb_shd(y, h, m); }
Vec m_holt(const Vec& y, int h, int, const Vec&) { return tsf::holt_forecast(y, h, false); }
Vec m_damped(const Vec& y, int h, int, const Vec&) { return tsf::holt_forecast(y, h, true); }
Vec m_ets(const Vec& y, int h, int m, const Vec&) { return tsf::ets_auto(y, m, h).forecast; }
Vec m_hw(const Vec& y, int h, int m, const Vec&) { return tsf::ets_holt_winters(y, m, h).forecast; }
Vec m_arima(const Vec& y, int h, int m, const Vec&) { return tsf::auto_arima_study(y, m, h).forecast; }
Vec m_dhr(const Vec& y, int h, int m, const Vec& per) { return tsf::dhr_arima(y, m, static_cast<int>(per.size()), 1, h).forecast; }
Vec m_crc(const Vec& y, int h, int, const Vec&) { return tsf::croston_classic(y, h); }
Vec m_crs(const Vec& y, int h, int, const Vec&) { return tsf::croston_sba(y, h); }
Vec m_cro(const Vec& y, int h, int, const Vec&) { return tsf::croston_optimized(y, h); }
Vec m_tsb(const Vec& y, int h, int, const Vec&) { return tsf::tsb(y, h); }
Vec m_adida(const Vec& y, int h, int, const Vec&) { return tsf::adida(y, h); }
Vec m_imapa(const Vec& y, int h, int, const Vec&) { return tsf::imapa(y, h); }
Vec m_dotm(const Vec& y, int h, int m, const Vec&) { return tsf::dotm_forecast(y, m, h, true); }
Vec m_ces(const Vec& y, int h, int m, const Vec&) { return tsf::ces_forecast(y, m, h); }
Vec m_atheta(const Vec& y, int h, int m, const Vec&) { return tsf::auto_theta_forecast(y, m, h, true); }
Vec m_mstl(const Vec& y, int h, int, const Vec& per) { return tsf::mstl_forecast(y, per, h); }
Vec m_mfles(const Vec& y, int h, int, const Vec& per) { return tsf::mfles_forecast(y, per, h); }
Vec m_tbats(const Vec& y, int h, int, const Vec& per) { return tsf::tbats_forecast(y, per, h); }
Vec m_holt_ets(const Vec& y, int h, int, const Vec&) { return tsf::ets_holt(y, h).forecast; }
Vec m_hist(const Vec& y, int h, int, const Vec&) { return tsf::historic_average(y, h); }
Vec m_wavg(const Vec& y, int h, int, const Vec&) { return tsf::window_average(y, h, 4); }
Vec m_swavg(const Vec& y, int h, int m, const Vec&) { return tsf::seasonal_window_average(y, h, m, 2); }
Vec m_ses_seas(const Vec& y, int h, int m, const Vec&) { return tsf::seasonal_es_optimized(y, h, m); }
Vec m_zero(const Vec&, int h, int, const Vec&) { return tsf::zero_model(h); }
Vec m_stlf_ets(const Vec& y, int h, int, const Vec& per) { return tsf::stlf_ets(y, per, h); }
Vec m_stlf_arima(const Vec& y, int h, int, const Vec& per) { return tsf::stlf_arima(y, per, h); }
Vec m_bagged_ets(const Vec& y, int h, int, const Vec& per) { return tsf::bagged_ets(y, per, h, 100, 0); }
Vec m_thief(const Vec& y, int h, int, const Vec& per) { return tsf::thief_ets(y, per, h); }
Vec m_mapa(const Vec& y, int h, int, const Vec& per) { return tsf::mapa_ets(y, per, h); }
Vec m_tslm(const Vec& y, int h, int m, const Vec&) { return tsf::tslm_forecast(y, h, m); }
// bats: R forecast::bats() on the series without a seasonal period (Box-Cox, ARMA errors, trend, damping by AIC), the
// non-seasonal model inside the tbats port.
Vec m_bats(const Vec& y, int h, int, const Vec&) { return tsf::tbats_forecast(y, Vec{}, h); }
Vec m_struct_ts(const Vec& y, int h, int m, const Vec&) { return tsf::struct_ts_forecast(y, h, m); }
Vec m_dshw(const Vec& y, int h, int, const Vec& per) { return tsf::dshw_forecast(y, per, h); }
Vec m_nnetar(const Vec& y, int h, int m, const Vec&) { return tsf::nnetar_forecast(y, h, m, 20, 0); }
Vec m_stm(const Vec& y, int h, int m, const Vec&) { return tsf::stm_forecast(y, m, h, true); }
Vec m_otm(const Vec& y, int h, int m, const Vec&) { return tsf::otm_forecast(y, m, h, true); }
Vec m_dstm(const Vec& y, int h, int m, const Vec&) { return tsf::dstm_forecast(y, m, h, true); }

// SCUM (Petropoulos & Svetunkov 2020): pointwise median of ets, auto_ces, arima and dotm, as the Python engine's
// forecast_scum (a failing or non-finite component is left out; fewer than two -> error). Components are the C++ ones:
// ets and arima reproduce R (the Python engine uses statsforecast's), auto_ces and dotm reproduce statsforecast.
// ARIMA uses the Python engine's arima_max_season = 200 rule (non-seasonal above it).
Vec scum(const Vec& y, int h, int m, int arima_max_season) {
    std::vector<Vec> fcs;
    std::string failed;
    auto add = [&](const char* name, auto&& fn) {
        try {
            Vec f = fn();
            bool ok = static_cast<int>(f.size()) >= h;
            for (int k = 0; ok && k < h; ++k) ok = std::isfinite(f[k]);
            if (ok) { f.resize(h); fcs.push_back(std::move(f)); return; }
            failed += std::string(failed.empty() ? "" : "; ") + name + ": non-finite";
        } catch (const std::exception& ex) {
            failed += std::string(failed.empty() ? "" : "; ") + name + ": " + ex.what();
        }
    };
    add("ets", [&] { return tsf::ets_auto(y, m, h).forecast; });
    add("auto_ces", [&] { return tsf::ces_forecast(y, m, h); });
    add("arima", [&] { return tsf::auto_arima_study(y, m <= arima_max_season ? m : 1, h).forecast; });
    add("dotm", [&] { return tsf::dotm_forecast(y, m, h, true); });
    if (fcs.size() < 2) throw std::runtime_error("scum: fewer than two components succeeded (" + failed + ")");
    Vec out(h);
    const size_t k = fcs.size();
    Vec col(k);
    for (int j = 0; j < h; ++j) {                       // np.median: middle value, or the mean of the two middle ones
        for (size_t c = 0; c < k; ++c) col[c] = fcs[c][j];
        std::sort(col.begin(), col.end());
        out[j] = (k % 2) ? col[k / 2] : (col[k / 2 - 1] + col[k / 2]) / 2.0;
    }
    return out;
}
Vec m_scum(const Vec& y, int h, int m, const Vec&) { return scum(y, h, m, 200); }

// ETS + ARIMA + Theta combinations (Python engine: py_sf.forecast_comb_eat): the equal-weight mean, or the pointwise
// median, of the C++ ets, arima (arima_max_season = 200 rule) and theta. A failing or non-finite component is left out
// (the mean / median of the others); fewer than two -> error.
Vec comb_eat(const Vec& y, int h, int m, bool median) {
    std::vector<Vec> fcs;
    std::string failed;
    auto add = [&](const char* name, auto&& fn) {
        try {
            Vec f = fn();
            bool ok = static_cast<int>(f.size()) >= h;
            for (int k = 0; ok && k < h; ++k) ok = std::isfinite(f[k]);
            if (ok) { f.resize(h); fcs.push_back(std::move(f)); return; }
            failed += std::string(failed.empty() ? "" : "; ") + name + ": non-finite";
        } catch (const std::exception& ex) {
            failed += std::string(failed.empty() ? "" : "; ") + name + ": " + ex.what();
        }
    };
    add("ets", [&] { return tsf::ets_auto(y, m, h).forecast; });
    add("arima", [&] { return tsf::auto_arima_study(y, m <= 200 ? m : 1, h).forecast; });
    add("theta", [&] { return tsf::theta_forecast(y, h, m); });
    if (fcs.size() < 2) throw std::runtime_error("comb_eat: fewer than two components succeeded (" + failed + ")");
    const size_t k = fcs.size();
    Vec out(h), col(k);
    for (int j = 0; j < h; ++j) {
        for (size_t c = 0; c < k; ++c) col[c] = fcs[c][j];
        if (median) {
            std::sort(col.begin(), col.end());
            out[j] = (k % 2) ? col[k / 2] : (col[k / 2 - 1] + col[k / 2]) / 2.0;
        } else {
            double s = 0.0;                             // numpy mean of 2-3 values: sequential sum / k
            for (size_t c = 0; c < k; ++c) s += col[c];
            out[j] = s / static_cast<double>(k);
        }
    }
    return out;
}
Vec m_comb_eat(const Vec& y, int h, int m, const Vec&) { return comb_eat(y, h, m, false); }
Vec m_comb_eat_med(const Vec& y, int h, int m, const Vec&) { return comb_eat(y, h, m, true); }

struct Entry { const char* name; Fn fn; };
const Entry METHODS[] = {
    {"naive", m_naive}, {"snaive", m_snaive}, {"drift", m_drift}, {"ses", m_ses}, {"theta", m_theta},
    {"naive2", m_naive2}, {"comb_shd", m_comb}, {"holt", m_holt}, {"holt_damped", m_damped}, {"ets", m_ets}, {"holt_winters", m_hw},
    {"arima", m_arima}, {"dhr_arima", m_dhr}, {"croston_classic", m_crc}, {"croston_sba", m_crs},
    {"croston_optimized", m_cro}, {"tsb", m_tsb}, {"adida", m_adida}, {"imapa", m_imapa}, {"dotm", m_dotm}, {"auto_ces", m_ces}, {"scum", m_scum}, {"auto_theta", m_atheta}, {"mstl", m_mstl}, {"auto_mfles", m_mfles}, {"tbats", m_tbats},
    {"holt_ets", m_holt_ets}, {"historic_average", m_hist}, {"window_average", m_wavg},
    {"seasonal_window_average", m_swavg}, {"seasonal_es", m_ses_seas}, {"zero_model", m_zero},
    {"stl_ets", m_stlf_ets}, {"stl_arima", m_stlf_arima}, {"bagged_ets", m_bagged_ets}, {"thief", m_thief}, {"mapa", m_mapa}, {"comb_eat", m_comb_eat}, {"comb_eat_median", m_comb_eat_med},
    {"tslm", m_tslm}, {"stm", m_stm}, {"otm", m_otm}, {"dstm", m_dstm}, {"bats", m_bats}, {"struct_ts", m_struct_ts},
    {"dshw", m_dshw}, {"nnetar", m_nnetar},
};

Fn find_method(const char* name) {
    for (const auto& e : METHODS)
        if (std::strcmp(e.name, name) == 0) return e.fn;
    return nullptr;
}

// Method settings, passed as "method?key=value&key=value" (values are validated by the Python engine first; a key
// that is not given takes the default of the Python engine).
struct Params {
    std::vector<std::pair<std::string, std::string>> kv;
    const std::string* find(const char* key) const {
        for (const auto& p : kv) if (p.first == key) return &p.second;
        return nullptr;
    }
    std::string str(const char* key, const char* def) const { const auto* v = find(key); return v ? *v : std::string(def); }
    int i(const char* key, int def) const { const auto* v = find(key); return v ? std::stoi(*v) : def; }
    double d(const char* key, double def) const { const auto* v = find(key); return v ? std::stod(*v) : def; }
};

Params parse_params(const std::string& q) {
    Params p;
    size_t a = 0;
    while (a < q.size()) {
        size_t b = q.find('&', a);
        if (b == std::string::npos) b = q.size();
        const std::string item = q.substr(a, b - a);
        const size_t eq = item.find('=');
        if (eq != std::string::npos) p.kv.emplace_back(item.substr(0, eq), item.substr(eq + 1));
        a = b + 1;
    }
    return p;
}

bool is_mult(const Params& p, const char* key) {
    const std::string e = p.str(key, "A");
    if (e == "A" || e == "a") return false;
    if (e == "M" || e == "m") return true;
    throw std::invalid_argument(std::string(key) + " must be 'A' or 'M'");
}

bool is_multiplicative_decomposition(const Params& p) {
    const std::string d = p.str("decomposition_type", "multiplicative");
    if (d == "multiplicative") return true;
    if (d == "additive") return false;
    throw std::invalid_argument("decomposition_type must be 'multiplicative' or 'additive'");
}

using PFn = Vec (*)(const Vec&, int, int, const Vec&, const Params&);
Vec p_hw(const Vec& y, int h, int m, const Vec&, const Params& p) {
    return tsf::ets_holt_winters(y, m, h, is_mult(p, "error_type"), p.i("max_season", 24)).forecast;
}
Vec p_holt_ets(const Vec& y, int h, int, const Vec&, const Params& p) { return tsf::ets_holt(y, h, is_mult(p, "error_type")).forecast; }
Vec p_dhr(const Vec& y, int h, int m, const Vec& per, const Params& p) {
    return tsf::dhr_arima(y, m, static_cast<int>(per.size()), p.i("fourier_k", 1), h).forecast;
}
Vec p_croston(const Vec& y, int h, int, const Vec&, const Params& p) { return tsf::croston_classic(y, h, p.d("alpha", 0.1)); }
Vec p_sba(const Vec& y, int h, int, const Vec&, const Params& p) { return tsf::croston_sba(y, h, p.d("alpha", 0.1)); }
Vec p_croston_opt(const Vec& y, int h, int, const Vec&, const Params& p) {
    return tsf::croston_optimized(y, h, p.d("alpha_min", 0.1), p.d("alpha_max", 0.3));
}
Vec p_ses(const Vec& y, int h, int, const Vec&, const Params& p) {
    return p.find("alpha") ? tsf::ses_fixed_forecast(y, h, p.d("alpha", 0.0)) : tsf::ses_forecast(y, h);
}
int ets_code(const Params& p, const char* key, const char* allowed) {     // Z -> -1, N -> 0, A -> 1, M -> 2
    const std::string v = p.str(key, "Z");
    if (v.size() != 1 || !std::strchr(allowed, v[0])) throw std::invalid_argument(std::string(key) + " must be one of " + allowed);
    return v[0] == 'Z' ? -1 : v[0] == 'N' ? 0 : v[0] == 'A' ? 1 : 2;
}
int yes_no(const Params& p, const char* key, const char* def) {           // auto -> -1, no -> 0, yes -> 1
    const std::string v = p.str(key, def);
    if (v == "auto") return -1;
    if (v == "no") return 0;
    if (v == "yes") return 1;
    throw std::invalid_argument(std::string(key) + " must be auto, yes or no");
}
Vec p_ets(const Vec& y, int h, int m, const Vec&, const Params& p) {
    return tsf::ets_spec(y, m, h, ets_code(p, "error", "ZAM"), ets_code(p, "trend", "ZNA"), ets_code(p, "season", "ZNAM"),
                         yes_no(p, "damped", "auto")).forecast;
}
// arima with parts of the study's chain switched off: log_transform = no skips the lambda = 0 attempt, seasonal = no
// fits non-seasonal models only. Both "yes" (the defaults) is auto_arima_study.
Vec p_arima(const Vec& y, int h, int m, const Vec&, const Params& p) {
    const bool lg = yes_no(p, "log_transform", "yes") != 0, seas = yes_no(p, "seasonal", "yes") != 0;
    const int mp = p.i("max_p", 5), mq = p.i("max_q", 5);
    if (lg && seas) return tsf::auto_arima_study(y, m, h, mp, mq).forecast;
    if (lg) { try { return tsf::auto_arima(y, m, seas, true, h, {}, {}, -1, mp, mq).forecast; } catch (const std::exception&) {} }
    if (seas) { try { return tsf::auto_arima(y, m, true, false, h, {}, {}, -1, mp, mq).forecast; } catch (const std::exception&) {} }
    return tsf::auto_arima(y, m, false, false, h, {}, {}, -1, mp, mq).forecast;
}
Vec p_tslm(const Vec& y, int h, int m, const Vec&, const Params& p) {
    return tsf::tslm_forecast(y, h, m, yes_no(p, "trend", "yes") != 0, yes_no(p, "season", "yes") != 0);
}
Vec p_struct_ts(const Vec& y, int h, int m, const Vec&, const Params& p) {
    const std::string t = p.str("type", "auto");
    const int type = t == "auto" ? 0 : t == "level" ? 1 : t == "trend" ? 2 : t == "BSM" ? 3 : -1;
    return tsf::struct_ts_forecast(y, h, m, type);
}
Vec p_tsb(const Vec& y, int h, int, const Vec&, const Params& p) { return tsf::tsb(y, h, p.d("alpha_d", 0.1), p.d("alpha_p", 0.1)); }
Vec p_dotm(const Vec& y, int h, int m, const Vec&, const Params& p) { return tsf::dotm_forecast(y, m, h, is_multiplicative_decomposition(p)); }
Vec p_atheta(const Vec& y, int h, int m, const Vec&, const Params& p) {
    return tsf::auto_theta_forecast(y, m, h, is_multiplicative_decomposition(p));
}
Vec p_ces(const Vec& y, int h, int m, const Vec&, const Params& p) {
    const std::string mod = p.str("model", "Z");
    if (mod.size() != 1) throw std::invalid_argument("auto_ces: model must be Z, N, S, P or F");
    return tsf::ces_forecast(y, m, h, mod[0], p.i("max_season", 24));
}
Vec p_mfles(const Vec& y, int h, int, const Vec& per, const Params& p) {
    return tsf::mfles_forecast(y, per, h, p.i("n_windows", 2), p.str("metric", "smape"));
}
Vec p_wavg(const Vec& y, int h, int, const Vec&, const Params& p) { return tsf::window_average(y, h, p.i("window_size", 4)); }
Vec p_swavg(const Vec& y, int h, int m, const Vec&, const Params& p) {
    return tsf::seasonal_window_average(y, h, m, p.i("window_size", 2));
}
Vec p_bagged(const Vec& y, int h, int, const Vec& per, const Params& p) {
    return tsf::bagged_ets(y, per, h, p.i("n_boot", 100), static_cast<uint32_t>(p.i("seed", 0)));
}
Vec p_scum(const Vec& y, int h, int m, const Vec& per, const Params& p);
Vec p_nnetar(const Vec& y, int h, int m, const Vec&, const Params& p) {
    return tsf::nnetar_forecast(y, h, m, p.i("repeats", 20), static_cast<uint32_t>(p.i("seed", 0)), p.i("p", 0), p.i("size", 0));
}
Vec p_stm(const Vec& y, int h, int m, const Vec&, const Params& p) { return tsf::stm_forecast(y, m, h, is_multiplicative_decomposition(p)); }
Vec p_otm(const Vec& y, int h, int m, const Vec&, const Params& p) { return tsf::otm_forecast(y, m, h, is_multiplicative_decomposition(p)); }
Vec p_dstm(const Vec& y, int h, int m, const Vec&, const Params& p) { return tsf::dstm_forecast(y, m, h, is_multiplicative_decomposition(p)); }

struct PEntry { const char* name; PFn fn; };
const PEntry PMETHODS[] = {
    {"holt_winters", p_hw}, {"holt_ets", p_holt_ets}, {"dhr_arima", p_dhr}, {"tsb", p_tsb}, {"dotm", p_dotm},
    {"auto_theta", p_atheta}, {"auto_ces", p_ces}, {"auto_mfles", p_mfles}, {"window_average", p_wavg},
    {"seasonal_window_average", p_swavg}, {"bagged_ets", p_bagged}, {"scum", p_scum},
    {"stm", p_stm}, {"otm", p_otm}, {"dstm", p_dstm}, {"nnetar", p_nnetar},
    {"ses", p_ses}, {"ets", p_ets}, {"arima", p_arima}, {"tslm", p_tslm}, {"struct_ts", p_struct_ts},
    {"croston_classic", p_croston}, {"croston_sba", p_sba}, {"croston_optimized", p_croston_opt},
};

Vec p_scum(const Vec& y, int h, int m, const Vec&, const Params& p) { return scum(y, h, m, p.i("arima_max_season", 200)); }

PFn find_pmethod(const std::string& name) {
    for (const auto& e : PMETHODS)
        if (name == e.name) return e.fn;
    return nullptr;
}

}  // namespace

// Both strings are built from the METHODS table, so they cannot fall behind it (before 2026-11-28 they were written by
// hand and missed 15 methods).
static const std::string& method_list(const char* sep) {
    static std::string comma, spaced;
    std::string& out = sep[1] ? spaced : comma;
    if (out.empty())
        for (const auto& e : METHODS) { if (!out.empty()) out += sep; out += e.name; }
    return out;
}

TSF_API const char* tsf_version() {
    static const std::string v = "tsfcore 0.5.0 (" + method_list(", ") + ")";
    return v.c_str();
}

TSF_API const char* tsf_methods() { return method_list(",").c_str(); }

// Test hook for auto.arima (the study's chain). info = {p, d, q, P, D, Q, period, drift, mean, step, loglik, aicc,
// sigma2}. Returns 0, or 1 on error (message in msg).
TSF_API int tsf_auto_arima(const double* y, int32_t n, int32_t freq, int32_t h, double* fc, double* info, char* msg,
                           int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::AutoArimaResult r = tsf::auto_arima_study(Vec(y, y + n), freq, h);
        std::copy(r.forecast.begin(), r.forecast.end(), fc);
        const double v[13] = {double(r.p), double(r.d), double(r.q), double(r.P), double(r.D), double(r.Q),
                              double(r.period), r.drift ? 1.0 : 0.0, r.mean ? 1.0 : 0.0, double(r.step),
                              r.loglik, r.aicc, r.sigma2};
        std::copy(v, v + 13, info);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Test hook: Q0 of an ARMA(p, q) by method 0 (Gardner, as R) or 1 (autocovariances); out gets r*r values.
TSF_API int tsf_arima_q0(const double* phi, int32_t p, const double* theta, int32_t q, int32_t method, double* out) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const Vec Q = tsf::arima_q0(Vec(phi, phi + p), Vec(theta, theta + q), method);
        std::copy(Q.begin(), Q.end(), out);
        return 0;
    } catch (...) { return 1; }
}

// Test hook: tsf_arima_fixed with user regressors (xreg: n x k column-major); coef gets up to 32 values.
TSF_API int tsf_arima_xreg(const double* y, int32_t n, const int32_t* ord, const int32_t* flags, const double* xreg,
                           int32_t k, double* coef, double* info, char* msg, int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        tsf::ArimaSpec s;
        s.p = ord[0]; s.d = ord[1]; s.q = ord[2]; s.P = ord[3]; s.D = ord[4]; s.Q = ord[5]; s.period = ord[6];
        s.include_mean = flags[0] != 0; s.drift = flags[1] != 0;
        s.method = flags[2] == 0 ? tsf::ArimaMethod::CSS : (flags[2] == 1 ? tsf::ArimaMethod::CSS_ML : tsf::ArimaMethod::ML);
        for (int j = 0; j < k; ++j) s.xreg.emplace_back(xreg + static_cast<int64_t>(j) * n, xreg + static_cast<int64_t>(j + 1) * n);
        const tsf::ArimaFit f = tsf::arima_fit(Vec(y, y + n), s);
        const size_t nc = std::min<size_t>(f.coef.size(), 32);
        std::copy(f.coef.begin(), f.coef.begin() + nc, coef);
        info[0] = f.loglik; info[1] = f.aic; info[2] = f.sigma2; info[3] = f.convergence; info[4] = static_cast<double>(nc);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Test hook: forecast::fourier terms (period, K) for times t0 + 1 .. t0 + len; out: len x ncol column-major (ncol <= 2K
// returned).
TSF_API int tsf_fourier(double period, int32_t K, int32_t t0, int32_t len, double* out) {
    try {
        const std::vector<Vec> X = tsf::fourier_terms(period, K, t0, len);
        for (size_t j = 0; j < X.size(); ++j) std::copy(X[j].begin(), X[j].end(), out + j * len);
        return static_cast<int>(X.size());
    } catch (...) { return -1; }
}

// Test hook: R's svd(X)$v and $d (lapack_svd.cpp). X is n x k column-major; v gets k x k column-major (as R's matrix).
// new_dnrm2: which reference dnrm2 the port uses (1 = LAPACK >= 3.10, R's). Returns 0, or 1 outside the ported paths.
TSF_API int tsf_r_svd(const double* X, int32_t n, int32_t k, int32_t new_dnrm2, double* v, double* d) {
    std::vector<Vec> cols(k);
    for (int j = 0; j < k; ++j) cols[j].assign(X + static_cast<int64_t>(j) * n, X + static_cast<int64_t>(j + 1) * n);
    tsf::r_svd_set_new_dnrm2(new_dnrm2 != 0);
    std::vector<Vec> V;
    Vec dv;
    const bool ok = tsf::r_svd_v(cols, V, &dv);
    tsf::r_svd_set_new_dnrm2(true);
    if (!ok) return 1;
    for (int j = 0; j < k; ++j)
        for (int i = 0; i < k; ++i) v[i + j * k] = V[i][j];
    std::copy(dv.begin(), dv.end(), d);
    return 0;
}

// Test hook for dhr_arima (K Fourier terms, one period): info as tsf_auto_arima. Returns 0, or 1 on error.
TSF_API int tsf_dhr_arima(const double* y, int32_t n, int32_t freq, int32_t K, int32_t h, double* fc, double* info,
                          char* msg, int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::AutoArimaResult r = tsf::dhr_arima(Vec(y, y + n), freq, 1, K, h);
        std::copy(r.forecast.begin(), r.forecast.end(), fc);
        const double v[13] = {double(r.p), double(r.d), double(r.q), double(r.P), double(r.D), double(r.Q),
                              double(r.period), r.drift ? 1.0 : 0.0, r.mean ? 1.0 : 0.0, double(r.step),
                              r.loglik, r.aicc, r.sigma2};
        std::copy(v, v + 13, info);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Test hook: the MSTL decomposition (xsa: n values) and the summed seasonal naive forecast (h values).
// Diagnostic hooks for bagged_ets: bld.mbb.bootstrap (out: num x n, row 0 = y; returns 0, 1 on error with msg) and
// R's RNG (out: k values of unif_rand() after set.seed(seed), then k values of sample(1:m, 1)).
TSF_API int tsf_bld_mbb(const double* y, int32_t n, int32_t freq, int32_t num, uint32_t seed, double* out, char* msg,
                        int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const std::vector<Vec> xs = tsf::bld_mbb_bootstrap(Vec(y, y + n), freq, num, seed);
        for (int32_t i = 0; i < num; ++i) std::copy(xs[i].begin(), xs[i].end(), out + static_cast<int64_t>(i) * n);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Diagnostic hook: loess(y ~ x, span, degree = 1) fitted values (R's interpolate surface, cell 0.2). Returns 0 / 1.
TSF_API int tsf_loess(const double* x, const double* y, int32_t n, double span, double* out) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const Vec f = tsf::loess_fit_1d(Vec(x, x + n), Vec(y, y + n), span);
        std::copy(f.begin(), f.end(), out);
        return 0;
    } catch (...) {
        return 1;
    }
}

// catch22 features (Rcatch22 v0.1.13 catch22_all, each on the z-scored series) of n_series series packed in
// values[offsets[i] .. offsets[i+1]); out gets n_series rows of CATCH22_N. Series shorter than 10 points, constant
// or holding non-finite values get NaN rows. study_fft = 1 reproduces the ranking study's stored values (its
// Rcatch22 build's FFT had unit twiddle factors).
TSF_API int tsf_catch22(const double* values, const int64_t* offsets, int32_t n_series, int32_t study_fft,
                        int32_t n_threads, double* out) {
    std::atomic<int32_t> next{0};
    auto work = [&]() {
        for (;;) {
            const int32_t i = next.fetch_add(1);
            if (i >= n_series) break;
            const double* y = values + offsets[i];
            const int n = static_cast<int>(offsets[i + 1] - offsets[i]);
            double* row = out + static_cast<int64_t>(i) * CATCH22_N;
            bool ok = n >= 10;
            bool varies = false;
            for (int k = 0; ok && k < n; ++k) {
                if (!std::isfinite(y[k])) ok = false;
                else if (y[k] != y[0]) varies = true;
            }
            if (ok && varies) catch22_all(y, n, row, study_fft ? 1 : 0);
            else std::fill(row, row + CATCH22_N, std::nan(""));
        }
    };
    int nt = n_threads > 0 ? n_threads : static_cast<int>(std::thread::hardware_concurrency());
    nt = std::max(1, std::min(nt, std::max<int32_t>(1, n_series)));
    if (nt == 1) {
        work();
    } else {
        std::vector<std::thread> pool;
        pool.reserve(nt);
        for (int t = 0; t < nt; ++t) pool.emplace_back(work);
        for (auto& th : pool) th.join();
    }
    return 0;
}
TSF_API int32_t tsf_catch22_count() { return CATCH22_N; }

// fracdiff::fracdiff(y, 0, 0, M = 100)$d (tsfeatures::hurst() is d + 0.5); NaN on failure.
TSF_API double tsf_fracdiff_d(const double* y, int32_t n) {
    try {
        return tsf::fracdiff_d(std::vector<double>(y, y + n), 100);
    } catch (...) {
        return std::nan("");
    }
}

// stats::stl(ts(x, frequency = period), s.window = "periodic" | s_window, robust): seasonal and trend into out_s, out_t.
TSF_API int tsf_stl(const double* x, int32_t n, double period, int32_t periodic, int32_t s_window, int32_t robust,
                    double* out_s, double* out_t) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::StlOut f = tsf::r_stl(Vec(x, x + n), period, periodic != 0, s_window, robust != 0);
        std::copy(f.seasonal.begin(), f.seasonal.end(), out_s);
        std::copy(f.trend.begin(), f.trend.end(), out_t);
        return 0;
    } catch (...) {
        return 1;
    }
}

// stats::supsmu(seq_len(n), y)$y (forecast::mstl's trend for non-seasonal series).
TSF_API void tsf_supsmu(const double* y, int32_t n, double* out) {
    std::vector<double> x(n);
    for (int32_t i = 0; i < n; ++i) x[i] = i + 1.0;
    const std::vector<double> s = tsf::supsmu(x, std::vector<double>(y, y + n));
    std::copy(s.begin(), s.end(), out);
}

// R's as.numeric(scale(x)): colMeans (long double), then x - mean divided by sqrt(sum(v^2) / (n - 1)) with R's long
// double sum (80-bit here, as in R on x86).
TSF_API void tsf_r_scale(const double* x, int32_t n, double* out) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    long double s = 0.0L;
    for (int32_t i = 0; i < n; ++i) s += x[i];
    const double mean = static_cast<double>(s / n);
    long double ss = 0.0L;
    for (int32_t i = 0; i < n; ++i) { out[i] = x[i] - mean; ss += static_cast<long double>(out[i] * out[i]); }
    const double sd = std::sqrt(static_cast<double>(ss) / (n - 1));
    for (int32_t i = 0; i < n; ++i) out[i] /= sd;
}

// tsfeatures::holt_parameters: forecast::ets(y, model = "AAN") (damped and undamped trend compared by AICc);
// out = (alpha, beta). Returns 1 when ets fails.
TSF_API int tsf_holt_params(const double* y, int32_t n, double* out) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::EtsResult f = tsf::ets_holt(Vec(y, y + n), 1);
        out[0] = f.alpha;
        out[1] = f.beta;
        return 0;
    } catch (...) {
        return 1;
    }
}
TSF_API const char* tsf_catch22_name(int32_t i) { return (i >= 0 && i < CATCH22_N) ? CATCH22_NAMES[i] : nullptr; }

// Diagnostic hook: R's x ^ y as the C++ engine computes it.
TSF_API double tsf_r_pow(double x, double y) { return tsf::rs::r_pow(x, y); }

// Diagnostic hook: forecast::BoxCox.lambda(x, "guerrero", lower, upper) for frequency freq.
TSF_API double tsf_boxcox_lambda(const double* x, int32_t n, double lower, double upper, double freq) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    return tsf::rs::box_cox_lambda(Vec(x, x + n), lower, upper, freq);
}

TSF_API void tsf_r_rng(uint32_t seed, int32_t k, int32_t m, double* out) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    tsf::rs::RRng a(seed);
    for (int32_t i = 0; i < k; ++i) out[i] = a.unif_rand();
    tsf::rs::RRng b(seed);
    for (int32_t i = 0; i < k; ++i) out[k + i] = b.sample1(m);
}

// Diagnostic hook: R mstl() as stl_ets / stl_arima use it (seasonally adjusted series, seasonal forecast). Returns the
// frequency, or 0 on error.
TSF_API int tsf_stlf_parts(const double* y, int32_t n, const double* periods, int32_t n_periods, int32_t h, double* xsa,
                           double* seas_fc) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::StlfParts r = tsf::r_mstl_parts(Vec(y, y + n), Vec(periods, periods + n_periods), h);
        std::copy(r.xsa.begin(), r.xsa.end(), xsa);
        std::copy(r.seas_fc.begin(), r.seas_fc.end(), seas_fc);
        return r.freq;
    } catch (...) {
        return 0;
    }
}

TSF_API int tsf_mstl_parts(const double* y, int32_t n, const double* periods, int32_t n_periods, int32_t h, double* xsa,
                           double* seas_fc) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::MstlParts r = tsf::mstl_parts(Vec(y, y + n), Vec(periods, periods + n_periods), h);
        std::copy(r.xsa.begin(), r.xsa.end(), xsa);
        std::copy(r.seas_fc.begin(), r.seas_fc.end(), seas_fc);
        return 0;
    } catch (...) { return 1; }
}

// Test hook: sklearn Lasso(alpha, fit_intercept = False, tol = 1e-3, max_iter = 10000) on X (n x k, column-major).
TSF_API void tsf_lasso(const double* X, int32_t n, int32_t k, const double* y, double alpha, double* coef) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    std::vector<Vec> cols(k);
    for (int j = 0; j < k; ++j) cols[j] = Vec(X + static_cast<size_t>(j) * n, X + static_cast<size_t>(j + 1) * n);
    const Vec w = tsf::sk_lasso(cols, Vec(y, y + n), alpha);
    std::copy(w.begin(), w.end(), coef);
}

// Global pooled regression over all series (values/offsets as tsf_forecast_batch): out is n_series x h; aliased gets the
// 1-based lag numbers of aliased (NA) coefficients (room for lag values), n_aliased their count. Returns 0, or 1 on
// error (message in msg).
TSF_API int tsf_pooled_regression(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                                  int32_t max_obs, double* out, int32_t* aliased, int32_t* n_aliased, char* msg,
                                  int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        std::vector<Vec> series(n_series);
        for (int32_t i = 0; i < n_series; ++i) series[i] = Vec(values + offsets[i], values + offsets[i + 1]);
        const tsf::PooledResult r = tsf::pooled_regression(series, lag, h, max_obs);
        for (int32_t i = 0; i < n_series; ++i) std::copy(r.forecasts[i].begin(), r.forecasts[i].end(), out + static_cast<int64_t>(i) * h);
        *n_aliased = static_cast<int32_t>(r.aliased.size());
        std::copy(r.aliased.begin(), r.aliased.end(), aliased);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Global CatBoost (training by the CatBoost command-line program, prediction by its model library). out: n_series x h.
// Returns 0, or 1 on error (message in msg).
// tsf_catboost_params: iterations, learning_rate, depth > 0 replace CatBoost's defaults (0 keeps the default).
TSF_API int tsf_catboost_params(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                                int32_t max_obs, const char* exe, const char* model_lib, const char* workdir, int32_t threads,
                                int32_t iterations, double learning_rate, int32_t depth, double* out, char* msg, int32_t len);
TSF_API int tsf_catboost(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                         int32_t max_obs, const char* exe, const char* model_lib, const char* workdir, int32_t threads,
                         double* out, char* msg, int32_t len) {
    return tsf_catboost_params(values, offsets, n_series, lag, h, max_obs, exe, model_lib, workdir, threads, 0, 0.0, 0, out, msg, len);
}
TSF_API int tsf_catboost_params(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                                int32_t max_obs, const char* exe, const char* model_lib, const char* workdir, int32_t threads,
                                int32_t iterations, double learning_rate, int32_t depth, double* out, char* msg, int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        std::vector<Vec> series(n_series);
        for (int32_t i = 0; i < n_series; ++i) series[i] = Vec(values + offsets[i], values + offsets[i + 1]);
        tsf::CatboostSetup s;
        s.exe = exe; s.model_lib = model_lib; s.workdir = workdir; s.threads = threads;
        s.iterations = iterations; s.learning_rate = learning_rate; s.depth = depth;
        const std::vector<Vec> f = tsf::catboost_forecast(series, lag, h, max_obs, s);
        for (int32_t i = 0; i < n_series; ++i) std::copy(f[i].begin(), f[i].end(), out + static_cast<int64_t>(i) * h);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Global LightGBM through LightGBM's C library (lib_path). params: LightGBM parameter string; rounds: iterations.
// out: n_series x h. Returns 0, or 1 on error (message in msg).
TSF_API int tsf_lightgbm(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                         int32_t max_obs, const char* lib_path, const char* params, int32_t rounds, double* out, char* msg,
                         int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        std::vector<Vec> series(n_series);
        for (int32_t i = 0; i < n_series; ++i) series[i] = Vec(values + offsets[i], values + offsets[i + 1]);
        tsf::LightgbmSetup s;
        s.lib = lib_path; s.params = params; s.rounds = rounds;
        const std::vector<Vec> f = tsf::lightgbm_forecast(series, lag, h, max_obs, s);
        for (int32_t i = 0; i < n_series; ++i) std::copy(f[i].begin(), f[i].end(), out + static_cast<int64_t>(i) * h);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Global LightGBM with M5-style features (lightgbm_feat_forecast); m = seasonal period. Returns 0 / 1 (msg).
TSF_API int tsf_lightgbm_feat(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                              int32_t m, int32_t max_obs, const char* lib_path, const char* params, int32_t rounds,
                              double* out, char* msg, int32_t len) {
    tsf::rs::X87Extended fpu_guard;
    try {
        std::vector<Vec> series(n_series);
        for (int32_t i = 0; i < n_series; ++i) series[i] = Vec(values + offsets[i], values + offsets[i + 1]);
        tsf::LightgbmSetup s;
        s.lib = lib_path; s.params = params; s.rounds = rounds;
        const std::vector<Vec> f = tsf::lightgbm_feat_forecast(series, lag, h, m, max_obs, s);
        for (int32_t i = 0; i < n_series; ++i) std::copy(f[i].begin(), f[i].end(), out + static_cast<int64_t>(i) * h);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Direct multi-horizon LightGBM (lightgbm_direct_forecast): one booster per forecast step. Same arguments as
// tsf_lightgbm_feat. Returns 0 / 1 (msg).
TSF_API int tsf_lightgbm_direct(const double* values, const int64_t* offsets, int32_t n_series, int32_t lag, int32_t h,
                                int32_t m, int32_t max_obs, const char* lib_path, const char* params, int32_t rounds,
                                double* out, char* msg, int32_t len) {
    tsf::rs::X87Extended fpu_guard;
    try {
        std::vector<Vec> series(n_series);
        for (int32_t i = 0; i < n_series; ++i) series[i] = Vec(values + offsets[i], values + offsets[i + 1]);
        tsf::LightgbmSetup s;
        s.lib = lib_path; s.params = params; s.rounds = rounds;
        const std::vector<Vec> f = tsf::lightgbm_direct_forecast(series, lag, h, m, max_obs, s);
        for (int32_t i = 0; i < n_series; ++i) std::copy(f[i].begin(), f[i].end(), out + static_cast<int64_t>(i) * h);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Diagnostic hook for auto.arima's differencing tests: out = {seas.heuristic, nsdiffs, ndiffs(after D), kpss stat
// of the level series}.
TSF_API void tsf_arima_tests(const double* y, int32_t n, int32_t freq, double* out) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    const Vec x(y, y + n);
    double s = std::numeric_limits<double>::quiet_NaN();
    try { s = tsf::seas_heuristic(x, freq); } catch (...) {}
    const int D = (n > 2 * freq && freq > 1) ? tsf::nsdiffs(x, freq) : 0;
    Vec dx = x;
    if (D > 0) { Vec t(dx.size() - freq); for (size_t i = 0; i < t.size(); ++i) t[i] = dx[i + freq] - dx[i]; dx = t; }
    out[0] = s; out[1] = D; out[2] = tsf::ndiffs(dx, 2); out[3] = tsf::kpss_stat(x);
}

// Diagnostic hook: one fixed ETS model; init gets the initial state (up to 26 values), par the smoothing parameters
// (alpha, [beta], [gamma], [phi]); returns lik (Inf on failure).
TSF_API double tsf_ets_debug(const double* y, int32_t n, int32_t m, int32_t e, int32_t t, int32_t s, int32_t d,
                             double* init, int32_t* n_init, double* par, int32_t* n_par) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        Vec iv, pv;
        const double lik = tsf::ets_debug(Vec(y, y + n), m, e, t, s, d != 0, iv, pv);
        *n_init = static_cast<int32_t>(std::min<size_t>(iv.size(), 26));
        std::copy(iv.begin(), iv.begin() + *n_init, init);
        *n_par = static_cast<int32_t>(pv.size());
        std::copy(pv.begin(), pv.end(), par);
        return lik;
    } catch (...) {
        *n_init = 0; *n_par = 0;
        return std::numeric_limits<double>::infinity();
    }
}

// Diagnostic hook: stats::arima with a fixed order. ord = {p,d,q,P,D,Q,period}; flags = {include_mean, drift, method
// (0 CSS, 1 CSS-ML, 2 ML)}; info = {loglik, aic, sigma2, var_ok, n_coef}; coef up to 16 values. Returns 0, or 1 on error.
TSF_API int tsf_arima_fixed(const double* y, int32_t n, const int32_t* ord, const int32_t* flags, int32_t h, double* fc,
                            double* coef, double* info, char* msg, int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        tsf::ArimaSpec s;
        s.p = ord[0]; s.d = ord[1]; s.q = ord[2]; s.P = ord[3]; s.D = ord[4]; s.Q = ord[5]; s.period = ord[6];
        s.include_mean = flags[0] != 0; s.drift = flags[1] != 0;
        s.method = flags[2] == 0 ? tsf::ArimaMethod::CSS : (flags[2] == 1 ? tsf::ArimaMethod::CSS_ML : tsf::ArimaMethod::ML);
        const tsf::ArimaFit f = tsf::arima_fit(Vec(y, y + n), s);
        const Vec p = tsf::arima_forecast(f, h);
        std::copy(p.begin(), p.end(), fc);
        const size_t nc = std::min<size_t>(f.coef.size(), 16);
        std::copy(f.coef.begin(), f.coef.begin() + nc, coef);
        info[0] = f.loglik; info[1] = f.aic; info[2] = f.sigma2; info[3] = f.var_ok ? 1 : 0; info[4] = static_cast<double>(nc);
        if (msg && len > 0) msg[0] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        if (msg && len > 0) { std::strncpy(msg, ex.what(), static_cast<size_t>(len - 1)); msg[len - 1] = '\0'; }
        return 1;
    }
}

// Test hook for ETS: fits one series; info = {aicc, lik, alpha, beta, gamma, phi}; model gets "ETS(x,y,z)".
// Returns 0 on success, 1 if no model could be fitted (message in model).
TSF_API int tsf_ets_fit(const double* y, int32_t n, int32_t m, int32_t h, double* fc, double* info, char* model, int32_t len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    try {
        const tsf::EtsResult r = tsf::ets_auto(Vec(y, y + n), m, h);
        std::copy(r.forecast.begin(), r.forecast.end(), fc);
        const double v[6] = {r.aicc, r.lik, r.alpha, r.beta, r.gamma, r.phi};
        std::copy(v, v + 6, info);
        std::strncpy(model, r.model.c_str(), static_cast<size_t>(len - 1));
        model[len - 1] = '\0';
        return 0;
    } catch (const std::exception& ex) {
        std::strncpy(model, ex.what(), static_cast<size_t>(len - 1));
        model[len - 1] = '\0';
        return 1;
    }
}

TSF_API int tsf_forecast_batch(const char* method, const double* values, const int64_t* offsets, int32_t n_series, int32_t h,
                               const int32_t* horizons, const double* periods, int32_t n_periods, int32_t n_threads,
                               double* out, int32_t* flags, char* msg, int32_t msg_len) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    if (!method || !values || !offsets || !out || !flags || n_series < 0 || h < 1) return -2;
    const std::string full(method);
    const size_t qpos = full.find('?');
    const std::string name = full.substr(0, qpos);
    Params params;
    PFn pfn = nullptr;
    Fn fn = nullptr;
    if (qpos != std::string::npos) {                 // settings given: only the methods that take them
        pfn = find_pmethod(name);
        if (!pfn) return -1;
        try { params = parse_params(full.substr(qpos + 1)); } catch (...) { return -2; }
    } else {
        fn = find_method(name.c_str());
        if (!fn) return -1;
    }
    const int m = tsf::r_frequency(periods, n_periods);
    const Vec pervec = (periods && n_periods > 0) ? Vec(periods, periods + n_periods) : Vec{};
    if (msg && msg_len > 0) msg[0] = '\0';
    std::mutex msg_mutex;
    bool msg_set = false;
    std::atomic<int32_t> next{0};

    auto work = [&]() {
        tsf::rs::X87Extended fpu_guard;          // per worker thread
        for (;;) {
            const int32_t i = next.fetch_add(1);
            if (i >= n_series) return;
            const int64_t a = offsets[i], b = offsets[i + 1];
            Vec y(values + a, values + b);
            const int hi = horizons ? std::clamp<int32_t>(horizons[i], 0, h) : h;
            double* row = out + static_cast<int64_t>(i) * h;
            std::fill(row, row + h, std::nan(""));
            flags[i] = 0;
            if (hi == 0 || y.empty()) continue;
            std::string why;
            Vec f;
            try {
                f = pfn ? pfn(y, hi, m, pervec, params) : fn(y, hi, m, pervec);
                if (static_cast<int>(f.size()) < hi) throw std::runtime_error("the model produced an incomplete horizon");
                for (int k = 0; k < hi; ++k)
                    if (!std::isfinite(f[k])) throw std::runtime_error("the model produced a non-finite value");
            } catch (const std::exception& ex) {
                why = name + ": " + ex.what();
            } catch (...) {
                why = name + ": unknown error";
            }
            if (!why.empty()) {
                flags[i] = 1;
                f = tsf::snaive(y, hi, m);
                std::lock_guard<std::mutex> lk(msg_mutex);
                if (!msg_set && msg && msg_len > 0) {
                    std::strncpy(msg, why.c_str(), static_cast<size_t>(msg_len - 1));
                    msg[msg_len - 1] = '\0';
                    msg_set = true;
                }
            }
            std::copy(f.begin(), f.begin() + hi, row);
        }
    };
    int nt = n_threads > 0 ? n_threads : static_cast<int>(std::thread::hardware_concurrency());
    nt = std::max(1, std::min(nt, std::max<int32_t>(1, n_series)));
    if (nt == 1) {
        work();
    } else {
        std::vector<std::thread> pool;
        pool.reserve(nt);
        for (int t = 0; t < nt; ++t) pool.emplace_back(work);
        for (auto& th : pool) th.join();
    }
    return 0;
}

// Test hook: in-sample SSE of the Holt fit (damped != 0 for damped Holt).
TSF_API double tsf_holt_sse(const double* y, int32_t n, int32_t damped) {
    tsf::rs::X87Extended fpu_guard;              // R runs with 64-bit x87 precision
    return tsf::holt_best_sse(Vec(y, y + n), damped != 0);
}
