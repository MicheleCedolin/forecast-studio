"""Builds catalog.yaml (run once; kept in the repository for traceability).

Girdiler
  * reference/experiments/fixed_horizon.R            -> lag, horizon, integer conversion, local/global method lists
  * reference/experiments/deep_learning_experiments.py -> deep model list (and a cross-check of lag/horizon)
  * DRIVE_FILES (below)                              -> real file names/sizes of the Drive `tsf_data` folder
Output: src/tsfstudio/data/catalog.yaml

Usage: python3 -I tools/build_catalog.py
"""
from __future__ import annotations

import collections
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]

# (file name, bytes, package) from the listing of Drive `tsf_data` (main) and `tsf_data/not used` (extra)
DRIVE_FILES = [
    ("traffic_hourly_dataset.tsf", 103476945, "main"), ("nn5_daily_dataset_without_missing_values.tsf", 1479606, "main"),
    ("m4_weekly_dataset.tsf", 2736081, "main"), ("m4_hourly_dataset.tsf", 1688095, "main"),
    ("m4_daily_dataset.tsf", 76262290, "main"), ("kdd_cup_2018_dataset_without_missing_values.tsf", 9925024, "main"),
    ("m3_monthly_dataset.tsf", 960208, "main"), ("traffic_weekly_dataset.tsf", 676465, "main"),
    ("tourism_monthly_dataset.tsf", 516457, "main"), ("fred_md_dataset.tsf", 487237, "main"),
    ("sample.tsf", 351888, "main"), ("car_parts_dataset_without_missing_values.tsf", 344870, "main"),
    ("m1_monthly_dataset.tsf", 313600, "main"), ("m3_quarterly_dataset.tsf", 253744, "main"),
    ("vehicle_trips_dataset_without_missing_values.tsf", 147792, "main"), ("hospital_dataset.tsf", 233355, "main"),
    ("tourism_quarterly_dataset.tsf", 226526, "main"), ("nn5_weekly_dataset.tsf", 215630, "main"),
    ("m3_yearly_dataset.tsf", 125743, "main"), ("tourism_yearly_dataset.tsf", 88771, "main"),
    ("m3_other_dataset.tsf", 80003, "main"), ("covid_deaths_dataset.tsf", 158234, "main"),
    ("m1_quarterly_dataset.tsf", 53754, "main"), ("m1_yearly_dataset.tsf", 30557, "main"),
    ("weather_dataset.tsf", 212401586, "extra"), ("temperature_rain_dataset_without_missing_values.tsf", 114753808, "extra"),
    ("solar_10_minutes_dataset.tsf", 24110029, "extra"), ("rideshare_dataset_without_missing_values.tsf", 7072724, "extra"),
    ("pedestrian_counts_dataset.tsf", 11901419, "extra"), ("m4_yearly_dataset.tsf", 6876712, "extra"),
    ("m4_quarterly_dataset.tsf", 17623972, "extra"), ("m4_monthly_dataset.tsf", 77554719, "extra"),
    ("london_smart_meters_dataset_without_missing_values.tsf", 977782457, "extra"),
    ("kaggle_web_traffic_weekly_dataset.tsf", 74880015, "extra"), ("electricity_hourly_dataset.tsf", 35932338, "extra"),
    ("dominick_dataset.tsf", 75954427, "extra"), ("australian_electricity_demand_dataset.tsf", 13422464, "extra"),
    ("bitcoin_dataset_without_missing_values.tsf", 583250, "extra"), ("electricity_weekly_dataset.tsf", 334919, "extra"),
    ("solar_weekly_dataset.tsf", 57779, "extra"), ("cif_2016_dataset.tsf", 108787, "extra"),
]
# Where to download each file: the dataset's own Zenodo record in the Monash Time Series Forecasting Archive (Godahewa et
# al. 2021; Zenodo community "forecasting"). One record per dataset/variant; each record holds <file stem>.zip, which
# contains exactly <file>. Verified 2026-11-29 through the Zenodo API: the zip name matches and the .tsf inside the zip
# (read from the zip's central directory) has the byte size given in DRIVE_FILES.
ZENODO_RECORDS = {
    "australian_electricity_demand_dataset.tsf": 4659727, "bitcoin_dataset_without_missing_values.tsf": 5122101,
    "cif_2016_dataset.tsf": 4656042, "dominick_dataset.tsf": 4654802, "electricity_hourly_dataset.tsf": 4656140,
    "electricity_weekly_dataset.tsf": 4656141, "kaggle_web_traffic_weekly_dataset.tsf": 4656664,
    "london_smart_meters_dataset_without_missing_values.tsf": 4656091, "m4_monthly_dataset.tsf": 4656480,
    "m4_quarterly_dataset.tsf": 4656410, "m4_yearly_dataset.tsf": 4656379, "pedestrian_counts_dataset.tsf": 4656626,
    "rideshare_dataset_without_missing_values.tsf": 5122232, "solar_10_minutes_dataset.tsf": 4656144,
    "solar_weekly_dataset.tsf": 4656151, "temperature_rain_dataset_without_missing_values.tsf": 5129091,
    "weather_dataset.tsf": 4654822, "car_parts_dataset_without_missing_values.tsf": 4656021,
    "covid_deaths_dataset.tsf": 4656009, "fred_md_dataset.tsf": 4654833, "hospital_dataset.tsf": 4656014,
    "kdd_cup_2018_dataset_without_missing_values.tsf": 4656756, "m1_monthly_dataset.tsf": 4656159,
    "m1_quarterly_dataset.tsf": 4656154, "m1_yearly_dataset.tsf": 4656193, "m3_monthly_dataset.tsf": 4656298,
    "m3_other_dataset.tsf": 4656335, "m3_quarterly_dataset.tsf": 4656262, "m3_yearly_dataset.tsf": 4656222,
    "m4_daily_dataset.tsf": 4656548, "m4_hourly_dataset.tsf": 4656589, "m4_weekly_dataset.tsf": 4656522,
    "nn5_daily_dataset_without_missing_values.tsf": 4656117, "nn5_weekly_dataset.tsf": 4656125,
    "tourism_monthly_dataset.tsf": 4656096, "tourism_quarterly_dataset.tsf": 4656093, "tourism_yearly_dataset.tsf": 4656103,
    "traffic_hourly_dataset.tsf": 4656132, "traffic_weekly_dataset.tsf": 4656135,
    "vehicle_trips_dataset_without_missing_values.tsf": 5122537,
    # referenced in the study scripts but not in the package
    "kaggle_web_traffic_dataset_without_missing_values.tsf": 4656075, "saugeenday_dataset.tsf": 4656058,
    "sunspot_dataset_without_missing_values.tsf": 4654722, "us_births_dataset.tsf": 4656049,
}
# Files that are not in a Zenodo record: (url or None, why).
M5_RELEASE = "https://github.com/MicheleCedolin/forecast-studio/releases/tag/data-m5"
M5_NOTE = ("Built from the M5 Kaggle data (M5 Forecasting - Accuracy) with tools/m5/build_m5_tsf.py; not in the Monash "
           "archive. Download the .tsf from this release.")
OTHER_SOURCES = {
    "sample.tsf": ("https://github.com/rakshitha123/TSForecasting/blob/master/tsf_data/sample.tsf",
                   "Not a Monash archive dataset: the sample file of the archive's code repository (same byte size)."),
    # Owner's decision (29 Nov 2026): the two M5 files are assets of this repository's GitHub release "data-m5".
    "m5_daily_dataset.tsf": (M5_RELEASE, M5_NOTE),
    "m5_item_state_daily_dataset.tsf": (M5_RELEASE, M5_NOTE),
}


def source_fields(file: str) -> dict:
    if file in ZENODO_RECORDS:
        return {"source_url": f"https://zenodo.org/records/{ZENODO_RECORDS[file]}"}
    url, why = OTHER_SOURCES[file]
    return {"source_url": url, "source_note": why}


# M5 (made in this work; sizes as in m5_tsf/out)
M5_FILES = [("m5_daily_dataset.tsf", 99129403), ("m5_item_state_daily_dataset.tsf", 31992314)]

DOMAIN = {
    "m1": "M1 competition (mixed)", "m3": "M3 competition (mixed)", "m4": "M4 competition (mixed)",
    "tourism": "Tourism", "nn5_daily": "ATM cash withdrawals (NN5)", "nn5_weekly": "ATM cash withdrawals (NN5)",
    "traffic": "Road occupancy (traffic)", "fred_md": "US macroeconomics (FRED-MD)", "hospital": "Hospital patient counts",
    "covid_deaths": "COVID-19 deaths", "car_parts": "Spare-parts demand (intermittent)", "vehicle_trips": "Vehicle trips",
    "kdd_cup": "Air quality (KDD Cup 2018)", "sample": "Sample dataset", "electricity": "Electricity consumption",
    "solar": "Solar power", "aus_elecdemand": "Australian electricity demand", "melbourne_pedestrian_counts": "Pedestrian counts",
    "rideshare": "Ride-hailing", "bitcoin": "Cryptocurrency", "cif_2016": "CIF 2016 competition (banking)",
    "dominick": "Retail sales (Dominick's)", "kaggle_web_traffic_weekly": "Web traffic", "london_smart_meters": "Smart-meter energy",
    "weather": "Weather", "temperature_rain": "Temperature and rainfall", "m5": "Retail unit sales (M5)",
}


def split_args(s: str) -> list[str]:
    return [x.strip() for x in re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)', s)]


def b(v: str) -> bool:
    return v.strip().upper() == "TRUE"


def parse_r_driver():
    src = (ROOT / "reference/experiments/fixed_horizon.R").read_text(encoding="utf-8", errors="replace")
    loc, glo = collections.defaultdict(dict), collections.defaultdict(dict)
    for m in re.finditer(r'^(#?)\s*do_fixed_horizon_(local|global)_forecasting\((.*)\)\s*$', src, re.M):
        comment, kind, args = m.groups()
        if comment:
            continue
        a = split_args(args)
        if kind == "local":
            ds, meth, f, extra = a[0].strip('"'), a[1].strip('"'), a[2].strip('"'), a[3:]
            loc[ds][meth] = (f, extra)
        else:
            ds, lag, f, meth, extra = a[0].strip('"'), int(a[1]), a[2].strip('"'), a[3].strip('"'), a[4:]
            glo[ds][meth] = (lag, f, extra)
    return loc, glo


def parse_dl():
    src = (ROOT / "reference/experiments/deep_learning_experiments.py").read_text(encoding="utf-8", errors="replace")
    dl = collections.defaultdict(dict)
    for m in re.finditer(r'^get_deep_nn_forecasts\((.*)\)\s*$', src, re.M):
        a = split_args(m.group(1))
        dl[a[0].strip('"')][a[3].strip('"')] = (int(a[1]), a[2].strip('"'), a[4:])
    return dl


def extras(extra: list[str]):
    key = index = None
    horizon = None
    integer = False
    # order: key, index, horizon, integer_conversion
    if len(extra) >= 1 and extra[0] != "NULL":
        key = extra[0].strip('"')
    if len(extra) >= 2 and extra[1] != "NULL":
        index = extra[1].strip('"')
    if len(extra) >= 3 and extra[2] != "NULL":
        horizon = int(extra[2])
    if len(extra) >= 4:
        integer = b(extra[3])
    return key, index, horizon, integer


def domain_of(ds_id: str) -> str:
    if ds_id in DOMAIN:
        return DOMAIN[ds_id]
    for k, v in DOMAIN.items():
        if ds_id.startswith(k):
            return v
    return "Other"


def main():
    loc, glo = parse_r_driver()
    dl = parse_dl()
    file_info = {n: (sz, grp) for n, sz, grp in DRIVE_FILES}
    entries, problems, missing = [], [], []
    seen_files = set()
    for ds_id in sorted(set(loc) | set(glo)):
        ref_file = (next(iter(glo[ds_id].values()))[1] if ds_id in glo else next(iter(loc[ds_id].values()))[0])
        if ref_file not in file_info:
            missing.append({"id": ds_id, "file": ref_file})
            continue
        size, grp = file_info[ref_file]
        seen_files.add(ref_file)
        # cross-check the local/global/deep settings
        ex_sets = {tuple(map(str, extras(e)[:4])) for (_, e) in loc.get(ds_id, {}).values()}
        ex_sets |= {tuple(map(str, extras(e)[:4])) for (_, _, e) in glo.get(ds_id, {}).values()}
        if len(ex_sets) > 1:
            problems.append(f"{ds_id}: different key/index/horizon/integer in the local/global calls: {ex_sets}")
        ex = (next(iter(loc[ds_id].values()))[1] if ds_id in loc else next(iter(glo[ds_id].values()))[2])
        key, index, horizon, integer = extras(ex)
        lags = {v[0] for v in glo.get(ds_id, {}).values()}
        if len(lags) != 1:
            problems.append(f"{ds_id}: global lag inconsistent/missing: {lags}")
        lag = next(iter(lags)) if lags else None
        dl_lags = {v[0] for v in dl.get(ds_id, {}).values()}
        if dl_lags and dl_lags != lags:
            problems.append(f"{ds_id}: derin model lag {dl_lags} != global lag {lags}")
        entries.append({
            "id": ds_id,
            "file": ref_file,
            "bytes": size,
            "bundle": grp,
            "domain": domain_of(ds_id),
            "lag": lag,
            "lag_origin": "study",
            "horizon_override": horizon,
            "integer_conversion": integer,
            "use_timestamps": bool(key and index),
            "local_methods": sorted(loc.get(ds_id, {}), key=["ses", "ets", "theta", "tbats", "arima", "dhr_arima"].index),
            "global_methods": sorted(glo.get(ds_id, {})),
            "deep_methods": sorted(dl.get(ds_id, {}), key=["feed_forward", "deepar", "nbeats", "wavenet", "transformer"].index),
            **source_fields(ref_file),
        })
    # files we have that the study did not use
    for name, size, grp in DRIVE_FILES:
        if name in seen_files:
            continue
        ds_id = name.replace("_dataset_without_missing_values.tsf", "").replace("_dataset.tsf", "").replace(".tsf", "")
        sug = {"london_smart_meters": 336, "sample": 25}.get(ds_id)
        entries.append({
            "id": ds_id, "file": name, "bytes": size, "bundle": grp, "domain": domain_of(ds_id),
            "lag": sug, "lag_origin": "suggested", "horizon_override": 8 if ds_id == "sample" else None,
            "integer_conversion": False, "use_timestamps": True,
            "local_methods": [], "global_methods": [], "deep_methods": [], **source_fields(name),
        })
    for name, size in M5_FILES:
        ds_id = "m5_item_store" if name == "m5_daily_dataset.tsf" else "m5_item_state"
        entries.append({
            "id": ds_id, "file": name, "bytes": size, "bundle": "m5", "domain": domain_of("m5"),
            "lag": 28, "lag_origin": "suggested", "horizon_override": None, "integer_conversion": True,
            "use_timestamps": True, "local_methods": [], "global_methods": [], "deep_methods": [],
            "wrmsse": name == "m5_daily_dataset.tsf", **source_fields(name),
        })
    out = {
        "schema": 1,
        "source_note": ("lag, horizon, integer conversion and method lists were taken from the study's fixed_horizon.R and "
                        "deep_learning_experiments.py; entries with lag_origin=suggested are not in the study."),
        "datasets": sorted(entries, key=lambda e: (e["bundle"], e["id"])),
        "referenced_but_not_bundled": [m | source_fields(m["file"]) for m in missing],
    }
    dst = ROOT / "src/tsfstudio/data/catalog.yaml"
    dst.write_text(yaml.safe_dump(out, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    print(f"written: {dst}  | datasets: {len(entries)} | not in the package: {[m['id'] for m in missing]}")
    for p in problems:
        print("WARNING:", p)
    total = sum(e["bytes"] for e in entries)
    print(f"total: {total/1e9:.2f} GB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
