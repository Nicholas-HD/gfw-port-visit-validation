"""
Profil data, dampak filter (Table II artikel), angka harmonisasi, agregasi bulanan GFW (RQ1), dan hitungan
event per terminal Batam.

Masukan
  Event GFW (common.read_gfw_events + attach_identity), port_facility_reference.csv
Keluaran
  data/processed/gfw_monthly.csv
      month (SGT), cleaning (baseline|conf4_720), subset (polygon|sgp), cross_country_rule (start|exclude|any),
      gt_version (all|gt_known_gt75), ship_group (All|Cargo|Passenger|Other|Unknown), n_events, n_vessels
      (conf4_720 hanya untuk subset sgp, negara awal, semua GT)
  data/processed/gfw_batam_terminal_monthly.csv
      month, facility_name, facility_match_quality, ships (passenger|non_passenger), n_events
  data/processed/dock_point_facility_match.csv   satu baris per titik dermaga unik (event baseline)
  outputs/tables/tbl2_filter_impact.csv          dampak filter, marginal dan berurutan
Kunci numbers.json : data.*, filter.*, harm.*

Catatan
  - Event kelas GEAR (pemancar AIS pada alat tangkap) dikeluarkan sebelum semua analisis karena bukan
    kapal; jumlahnya dilaporkan.
  - Grup 'All' = semua kelompok kapal kecuali GEAR (termasuk Unknown).

Pemakaian (dari folder induk scripts/):  python scripts/build_gfw_monthly.py
"""

import pandas as pd

import config
from common import (apply_rules, attach_identity, filter_impact, haversine_km, match_facilities,
                    read_gfw_events, record_numbers)

SHIPS = {"passenger": ["Passenger"], "non_passenger": ["Cargo", "Other", "Unknown"]}


def load_vessel_events():
    """Event dalam jendela studi, dengan identitas; GEAR dipisahkan. Mengembalikan (event kapal, n_gear)."""
    events = attach_identity(read_gfw_events())
    gear = events["ship_group"] == "Excluded"
    return events[~gear].reset_index(drop=True), int(gear.sum()), events


def profile(window_all, vessels, base):
    shares = lambda s: (100 * s.value_counts(normalize=True)).to_dict()
    grp, ctry = shares(base["ship_group"]), shares(base["start_country"])
    record_numbers("build_gfw_monthly.py", {
        "data.n_events_window": (len(window_all), "{:,}"),
        "data.n_months": (window_all["month"].nunique(), "{:,}"),
        "data.n_vessel_ids": (window_all["vessel_id"].nunique(), "{:,}"),
        "data.n_mmsi": (window_all["vessel_ssvid"].nunique(), "{:,}"),
        "data.n_port_ids_start": (window_all["startAnchorage_id"].nunique(), "{:,}"),
        "data.n_gear_events": (len(window_all) - len(vessels), "{:,}"),
        "data.n_vessel_events": (len(vessels), "{:,}"),
        "data.n_events_baseline": (len(base), "{:,}"),
        "data.pct_retained_baseline": (100 * len(base) / len(vessels), "{:.1f}%"),
        "data.share_passenger_pct": (grp.get("Passenger", 0.0), "{:.1f}%"),
        "data.share_cargo_pct": (grp.get("Cargo", 0.0), "{:.1f}%"),
        "data.share_other_pct": (grp.get("Other", 0.0), "{:.1f}%"),
        "data.share_unknown_pct": (grp.get("Unknown", 0.0), "{:.1f}%"),
        "data.share_sgp_pct": (ctry.get("sgp", 0.0), "{:.1f}%"),
        "data.share_idn_pct": (ctry.get("idn", 0.0), "{:.1f}%"),
        "data.share_mys_pct": (ctry.get("mys", 0.0), "{:.1f}%"),
    })


def filter_impact_table(vessels):
    impact, trail = filter_impact(vessels, config.BASELINE)
    labels = {"confidence": "Confidence ≥ 3", "duration": "Duration ≤ 720 h",
              "dock_scope": "Dock scope: all visits kept", "overlap": "Same-MMSI overlaps removed"}
    impact.insert(0, "rule", impact["filter"].map(labels))
    config.TABLE_DIR.mkdir(parents=True, exist_ok=True)
    impact.to_csv(config.TABLE_DIR / "tbl2_filter_impact.csv", index=False)
    trail.to_csv(config.TABLE_DIR / "tbl2_filter_trail.csv", index=False)
    row = impact.set_index("filter")
    record_numbers("build_gfw_monthly.py", {
        "filter.conf_n_marginal": (row.loc["confidence", "removed_marginal"], "{:,}"),
        "filter.conf_pct_marginal": (row.loc["confidence", "pct_marginal"], "{:.2f}%"),
        "filter.conf_pct_sequential": (row.loc["confidence", "pct_sequential"], "{:.2f}%"),
        "filter.dur_n_marginal": (row.loc["duration", "removed_marginal"], "{:,}"),
        "filter.dur_pct_marginal": (row.loc["duration", "pct_marginal"], "{:.2f}%"),
        "filter.dur_pct_sequential": (row.loc["duration", "pct_sequential"], "{:.2f}%"),
        "filter.overlap_pct_marginal": (row.loc["overlap", "pct_marginal"], "{:.2f}%"),
        "filter.overlap_pct_sequential": (row.loc["overlap", "pct_sequential"], "{:.2f}%"),
        "filter.overlap_n_sequential": (row.loc["overlap", "removed_sequential"], "{:,}"),
    })
    print(impact.round(3).to_string(index=False))


def harmonisation_checks(window_all, base):
    utc_month = window_all["start_utc"].dt.strftime("%Y-%m")
    vessels_in_window = window_all.drop_duplicates("vessel_id")
    known = base["tonnage_gt"].notna()
    sgp_pax = base[(base["start_country"] == "sgp") & (base["ship_group"] == "Passenger")]
    record_numbers("build_gfw_monthly.py", {
        "harm.sgt_shift_pct": (100 * (utc_month != window_all["month"]).mean(), "{:.2f}%"),
        "harm.gt_coverage_vessel_pct": (100 * vessels_in_window["tonnage_gt"].notna().mean(), "{:.1f}%"),
        "harm.gt_coverage_event_pct": (100 * known.mean(), "{:.1f}%"),
        "harm.gt_over75_of_known_pct": (100 * (base.loc[known, "tonnage_gt"] > config.GT_THRESHOLD).mean(), "{:.2f}%"),
        "harm.cross_country_pct": (100 * base["cross_country"].mean(), "{:.1f}%"),
        "harm.cross_country_ff_pct": (100 * (base["cross_country"] & ~base["start_dock"] & ~base["end_dock"]).sum()
                                      / max(base["cross_country"].sum(), 1), "{:.1f}%"),
        "harm.n_sgp_events_baseline": (int((base["start_country"] == "sgp").sum()), "{:,}"),
        # dapatkah kunjungan penumpang Singapura dipecah per rute/terminal? (porsi port id terbanyak)
        "harm.sgp_pax_main_portid": (sgp_pax["startAnchorage_id"].mode().iloc[0], "{}"),
        "harm.sgp_pax_main_portid_pct": (100 * sgp_pax["startAnchorage_id"].value_counts(normalize=True).iloc[0], "{:.1f}%"),
        "harm.sgp_pax_docked_pct": (100 * (sgp_pax["start_dock"] | sgp_pax["end_dock"]).mean(), "{:.1f}%"),
        # kelas FISHING tetap di kelompok Other (MPA tidak punya kategori perikanan)
        "harm.fishing_share_pct": (100 * (base["shiptype"] == "FISHING").mean(), "{:.1f}%"),
        "harm.fishing_share_sgp_pct": (100 * (base.loc[base["start_country"] == "sgp", "shiptype"] == "FISHING").mean(),
                                       "{:.1f}%"),
    })


def subset_masks(base):
    """Mask (subset, aturan lintas negara). 'start' = negara port id awal (utama); 'exclude' = event lintas
    negara dibuang; 'any' = kunjungan yang mulai ATAU berakhir di negara itu (uji tambahan)."""
    allrows = pd.Series(True, index=base.index)
    s_sgp, e_sgp, cross = base["start_country"] == "sgp", base["end_country"] == "sgp", base["cross_country"]
    return {
        ("polygon", "start"): allrows, ("polygon", "exclude"): ~cross, ("polygon", "any"): allrows,
        ("sgp", "start"): s_sgp, ("sgp", "exclude"): s_sgp & ~cross, ("sgp", "any"): s_sgp | e_sgp,
    }


def counts(df, masks, gt_versions, cleaning, months):
    rows = []
    gts = {"all": pd.Series(True, index=df.index), "gt_known_gt75": df["tonnage_gt"] > config.GT_THRESHOLD}
    groups = {"All": pd.Series(True, index=df.index)}
    groups.update({g: df["ship_group"] == g for g in ["Cargo", "Passenger", "Other", "Unknown"]})
    for (sname, rname), smask in masks.items():
        for gname in gt_versions:
            for grp, grpmask in groups.items():
                sel = df[smask & gts[gname] & grpmask]
                agg = (sel.groupby("month").agg(n_events=("id", "size"), n_vessels=("vessel_id", "nunique"))
                       .reindex(months, fill_value=0).reset_index())
                rows.append(agg.assign(cleaning=cleaning, subset=sname, cross_country_rule=rname, gt_version=gname,
                                       ship_group=grp))
    return rows


def monthly_counts(base, conf4):
    """Hitungan bulanan untuk aturan baseline (semua varian) dan varian confidence = 4 (Singapura, negara awal)."""
    months = pd.Index(sorted(base["month"].unique()), name="month")
    rows = counts(base, subset_masks(base), ["all", "gt_known_gt75"], "baseline", months)
    rows += counts(conf4, {("sgp", "start"): conf4["start_country"] == "sgp"}, ["all"], "conf4_720", months)
    out = pd.concat(rows, ignore_index=True)[["month", "cleaning", "subset", "cross_country_rule", "gt_version",
                                             "ship_group", "n_events", "n_vessels"]]
    out.to_csv(config.PROCESSED_DIR / "gfw_monthly.csv", index=False)
    sgp = out.query("cleaning == 'baseline' and subset == 'sgp' and cross_country_rule == 'start' "
                    "and gt_version == 'all' and ship_group == 'All'")
    print(f"  gfw_monthly.csv: {len(out):,} baris; SGP baseline per bulan: median {sgp['n_events'].median():,.0f}")


def spatial_inclusion(vessels):
    """Filter wilayah API berlaku pada lokasi kunjungan (lat/lon event); titik anchorage bisa di luar poligon."""
    p = config.POLYGON
    outside = lambda lat, lon: ~(lat.between(p["lat_min"], p["lat_max"]) & lon.between(p["lon_min"], p["lon_max"]))
    dist_m = 1000 * haversine_km(vessels["lat"], vessels["lon"], vessels["intermediateAnchorage_lat"],
                                 vessels["intermediateAnchorage_lon"])
    record_numbers("build_gfw_monthly.py", {
        "data.visit_loc_outside_pct": (100 * outside(vessels["lat"], vessels["lon"]).mean(), "{:.2f}%"),
        "data.start_anchorage_outside_pct": (100 * outside(vessels["startAnchorage_lat"],
                                                           vessels["startAnchorage_lon"]).mean(), "{:.2f}%"),
        "data.end_anchorage_outside_pct": (100 * outside(vessels["endAnchorage_lat"],
                                                         vessels["endAnchorage_lon"]).mean(), "{:.1f}%"),
        "data.visit_loc_intermediate_max_m": (float(dist_m.max()), "{:.0f} m"),
    })


def batam_terminal_counts(base):
    """Titik dermaga event: titik awal bila atDock awal, selain itu titik akhir bila atDock akhir."""
    docked = base[base["start_dock"] | base["end_dock"]].copy()
    use_start = docked["start_dock"]
    docked["lat"] = docked["startAnchorage_lat"].where(use_start, docked["endAnchorage_lat"]).round(6)
    docked["lon"] = docked["startAnchorage_lon"].where(use_start, docked["endAnchorage_lon"]).round(6)
    docked["dock_port_id"] = docked["startAnchorage_id"].where(use_start, docked["endAnchorage_id"])
    points = docked[["lat", "lon"]].drop_duplicates().reset_index(drop=True)
    matched = match_facilities(points)
    matched.to_csv(config.PROCESSED_DIR / "dock_point_facility_match.csv", index=False)
    docked = docked.merge(matched, on=["lat", "lon"], how="left")
    docked["ships"] = docked["ship_group"].map({g: k for k, gs in SHIPS.items() for g in gs})
    facilities = {spec["facility"] for spec in config.BPBATAM_GROUPS.values()}
    sel = docked[docked["facility_name"].isin(facilities)]
    out = (sel.groupby(["month", "facility_name", "facility_match_quality", "ships"]).size()
           .rename("n_events").reset_index())
    out.to_csv(config.PROCESSED_DIR / "gfw_batam_terminal_monthly.csv", index=False)

    # perbandingan utama berbasis port id titik dermaga (lihat config.BPBATAM_COMPARISONS)
    comp = []
    for name, spec in config.BPBATAM_COMPARISONS.items():
        m = docked["dock_port_id"].isin(spec["gfw_port_ids"]) & (docked["ships"] == spec["ships"])
        comp.append(docked[m].groupby("month").size().rename("n_events").reset_index().assign(comparison=name))
    pd.concat(comp, ignore_index=True).to_csv(config.PROCESSED_DIR / "gfw_batam_comparison_monthly.csv", index=False)

    amb = sel["facility_match_quality"].eq("Ambigu")
    q = matched["facility_match_quality"].value_counts(dropna=False)
    record_numbers("build_gfw_monthly.py", {
        "harm.n_dock_points": (len(matched), "{:,}"),
        "harm.n_dock_points_matched": (int(matched["facility_name"].notna().sum()), "{:,}"),
        "harm.n_dock_points_ambiguous": (int(q.get("Ambigu", 0)), "{:,}"),
        "rq1b.pct_events_ambiguous": (100 * amb.mean(), "{:.1f}%"),
    })
    print(f"  titik dermaga: {len(matched)}; cocok {matched['facility_name'].notna().sum()}; "
          f"Ambigu {q.get('Ambigu', 0)}; event Batam di titik Ambigu {100 * amb.mean():.1f}%")
    print(sel.groupby(["facility_name", "facility_match_quality"]).size().to_string())


def main():
    vessels, n_gear, window_all = load_vessel_events()
    base, _ = apply_rules(vessels, **config.BASELINE)
    print(f"Event jendela: {len(window_all):,} | GEAR: {n_gear:,} | kapal: {len(vessels):,} | baseline: {len(base):,}")
    profile(window_all, vessels, base)
    filter_impact_table(vessels)
    harmonisation_checks(window_all, base)
    spatial_inclusion(vessels)
    conf4, _ = apply_rules(vessels, **config.CONF4_VARIANT)
    monthly_counts(base, conf4)
    batam_terminal_counts(base)
    # titik anchorage awal + jumlah event baseline, untuk peta Fig. 1
    (base.groupby(["startAnchorage_lat", "startAnchorage_lon", "startAnchorage_id", "start_country"]).size()
     .rename("n_events").reset_index().to_csv(config.PROCESSED_DIR / "gfw_anchorage_points.csv", index=False))


if __name__ == "__main__":
    main()
