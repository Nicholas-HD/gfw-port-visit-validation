"""
RQ3 - katalog artefak struktural event GFW untuk trafik komersial.

Masukan
  Event GFW dalam jendela studi (common.read_gfw_events + attach_identity)
  outputs/tables/rq1b_facility_attribution.csv (validate_external.py) untuk artefak atribusi dermaga
Keluaran
  outputs/tables/tbl4_artifact_catalog.csv
  outputs/tables/rq3_duration_by_confidence.csv   n, median, P90, % > 720 jam per confidence
  outputs/tables/rq3_long_duration_by_group.csv   % > 720 jam per kelompok kapal
  outputs/tables/rq3_visual_check_sample.csv      30 event confidence 2 acak untuk dinilai manual
Kunci numbers.json : rq3.*

Basis persentase: event kapal dalam jendela studi (GEAR dikeluarkan), kecuali baris GEAR sendiri
yang dihitung terhadap seluruh event dalam jendela dan dilaporkan terpisah dari kapal tanpa identitas.
Interpretasi field anchorage mengikuti dokumentasi GFW (lokasi kunjungan = port stop pertama,
atau port gap pertama bila tidak ada stop); penyebab gagalnya atribusi terminal tidak diselidiki.

Pemakaian (dari folder induk scripts/):  python scripts/artifact_diagnostics.py
"""

import numpy as np
import pandas as pd

import config
from common import apply_rules, attach_identity, flag_overlaps, haversine_km, read_gfw_events, record_numbers

UNNAMED = r"^[a-z]{3}-[a-z]{3}-\d+$"


def same_xy(df, a, b):
    return ((df[f"{a}Anchorage_lat"].round(5) == df[f"{b}Anchorage_lat"].round(5))
            & (df[f"{a}Anchorage_lon"].round(5) == df[f"{b}Anchorage_lon"].round(5)))


def duration_by_confidence(v):
    out = v.groupby("confidence")["duration_h"].agg(
        n="size", median="median", p90=lambda x: x.quantile(0.9),
        pct_over_720h=lambda x: 100 * (x > config.LONG_DURATION_H).mean()).reset_index()
    out.to_csv(config.TABLE_DIR / "rq3_duration_by_confidence.csv", index=False)
    return out.set_index("confidence")


def long_by_group(v):
    out = (v.groupby("ship_group")["duration_h"]
           .agg(n="size", pct_over_720h=lambda x: 100 * (x > config.LONG_DURATION_H).mean()).reset_index())
    out.to_csv(config.TABLE_DIR / "rq3_long_duration_by_group.csv", index=False)
    return out.set_index("ship_group")


def surge_months(v, group="Other", z_cut=3.5):
    """Bulan dengan lonjakan event kelompok kapal tertentu (subset Singapura, aturan baseline):
    robust z = 0,6745 (x - median) / MAD > z_cut. Melaporkan jumlah kapal berbeda pada bulan itu."""
    base, _ = apply_rules(v, **config.BASELINE)
    s = base[(base["start_country"] == "sgp") & (base["ship_group"] == group)]
    m = s.groupby("month").agg(events=("id", "size"), vessels=("vessel_id", "nunique"))
    mad = (m["events"] - m["events"].median()).abs().median()
    m["robust_z"] = 0.6745 * (m["events"] - m["events"].median()) / mad
    m.reset_index().to_csv(config.TABLE_DIR / f"rq3_monthly_{group.lower()}_sgp.csv", index=False)
    return m, m[m["robust_z"] > z_cut]


def visual_check_sample(v, n=config.N_VISUAL_CHECK, seed=config.SEED):
    s = v[v["confidence"] == 2].sample(n=n, random_state=seed)
    cols = ["id", "vessel_id", "vessel_ssvid", "start", "end", "duration_h", "startAnchorage_id",
            "endAnchorage_id", "lat", "lon", "ship_group"]
    s = s[cols].assign(verdict="", note="")
    s.to_csv(config.TABLE_DIR / "rq3_visual_check_sample.csv", index=False)


def main():
    window = attach_identity(read_gfw_events())
    v = window[window["ship_group"] != "Excluded"].reset_index(drop=True)
    N = len(v)
    pct = lambda k: 100 * k / N

    inter_pid = (v["intermediateAnchorage_id"] == v["startAnchorage_id"]).mean() * 100
    inter_xy = same_xy(v, "intermediate", "start").mean() * 100
    loc_inter_max = 1000 * haversine_km(v["lat"], v["lon"], v["intermediateAnchorage_lat"],
                                        v["intermediateAnchorage_lon"]).max()
    long = v["duration_h"] > config.LONG_DURATION_H
    long_same_pid = (v.loc[long, "startAnchorage_id"] == v.loc[long, "endAnchorage_id"]).mean() * 100
    long_same_xy = same_xy(v[long], "start", "end").mean() * 100
    dc = duration_by_confidence(v)
    lg = long_by_group(v)
    cross = v["cross_country"]
    cross_ff = (cross & ~v["start_dock"] & ~v["end_dock"]).sum() / cross.sum() * 100
    per_mmsi = v.groupby("vessel_ssvid")["vessel_id"].nunique()
    multi = per_mmsi[per_mmsi > 1]
    ev_multi = v["vessel_ssvid"].isin(multi.index).mean() * 100
    ov_vid = int(flag_overlaps(v, "vessel_id").sum())
    ov_mmsi = int(flag_overlaps(v, "vessel_ssvid").sum())
    filt = v[(v["confidence"] >= 3) & (v["duration_h"] <= config.LONG_DURATION_H)]
    ov_mmsi_f = int(flag_overlaps(filt, "vessel_ssvid").sum())
    gear = int((window["ship_group"] == "Excluded").sum())
    unknown = int((v["ship_group"] == "Unknown").sum())
    unnamed_mask = v["startAnchorage_id"].str.match(UNNAMED)
    unnamed_ids = v.loc[unnamed_mask, "startAnchorage_id"].value_counts()
    utc_month = v["start_utc"].dt.strftime("%Y-%m")
    shift = (utc_month != v["month"]).sum()
    attr = pd.read_csv(config.TABLE_DIR / "rq1b_facility_attribution.csv").set_index("terminal_group")
    other_m, surges = surge_months(v)
    # kelas kapal: kunjungan Singapura oleh kapal besar (GT >= 5.000, hampir pasti kargo/tanker) per kelas GFW
    base, _ = apply_rules(v, **config.BASELINE)
    sg = base[base["start_country"] == "sgp"]
    large = sg[sg["tonnage_gt"] >= 5000]
    large_share = 100 * large["ship_group"].value_counts(normalize=True)
    visual_check_sample(v)

    catalog = [
        ("Start and intermediate anchorage coincide",
         f"Equal at port-id level in {inter_pid:.2f}% and at coordinate level in {inter_xy:.1f}% of events; the "
         f"intermediate anchorage lies within {loc_inter_max:.0f} m of the visit location in every event",
         int(round(inter_xy / 100 * N)), inter_xy,
         "The three anchorage fields describe in effect one stop location and one end location",
         "Treat as one stop location; do not derive routes from the three anchorage fields"),
        ("Terminal attribution unreliable",
         f"Facility matching within 4 km reproduced BP Batam calls at Batam Centre ({attr.loc['Batam Centre', 'ratio']:.2f}) "
         f"but not at Harbour Bay ({attr.loc['Harbour Bay', 'ratio']:.3f}) or Kabil ({attr.loc['Kabil', 'ratio']:.3f})",
         np.nan, np.nan,
         "Terminal-level counts are unreliable without verification",
         "Aggregate to port-id level; verify terminal attribution case by case"),
        ("Very long visits (> 720 h)",
         f"{pct(long.sum()):.2f}% of events; {long_same_pid:.1f}% of these start and end at the same port id "
         f"({long_same_xy:.1f}% at the same coordinates)",
         int(long.sum()), pct(long.sum()),
         "Inflate upper duration percentiles (P90) far more than counts",
         "Filter (not clip) above 720 h; report sensitivity"),
        ("Low-confidence visits (confidence 2 and 3)",
         f"Confidence 2: {pct((v['confidence'] == 2).sum()):.2f}% of events, median {dc.loc[2, 'median']:.1f} h, "
         f"{dc.loc[2, 'pct_over_720h']:.1f}% longer than 720 h; confidence 3: {pct((v['confidence'] == 3).sum()):.2f}%, "
         f"median {dc.loc[3, 'median']:.1f} h, {dc.loc[3, 'pct_over_720h']:.1f}%; confidence 4: median "
         f"{dc.loc[4, 'median']:.1f} h, {dc.loc[4, 'pct_over_720h']:.1f}%",
         int((v["confidence"] < 4).sum()), pct((v["confidence"] < 4).sum()),
         "Mostly very long visits; weaken month-to-month agreement with official statistics",
         "Keep confidence = 4 for statistics (at minimum ≥ 3 with the 720 h filter)"),
        ("Cross-country visits",
         f"{pct(cross.sum()):.1f}% of events start and end at port ids in different countries; {cross_ff:.1f}% of these never dock",
         int(cross.sum()), pct(cross.sum()),
         "Country totals depend on the assignment rule (start, end, either)",
         "Assign to the start country and report the start-or-end variant"),
        ("One MMSI, several vessel_id",
         f"{len(multi):,} MMSI ({100 * len(multi) / len(per_mmsi):.1f}% of MMSI) map to more than one vessel_id; "
         f"{ev_multi:.1f}% of events involve them",
         int(round(ev_multi / 100 * N)), ev_multi,
         "MMSI-level aggregation merges distinct identities",
         "Use vessel_id as the vessel key"),
        ("Overlapping visits",
         f"{ov_vid} overlaps per vessel_id; {pct(ov_mmsi):.2f}% per MMSI before and "
         f"{100 * ov_mmsi_f / len(filt):.3f}% after confidence and duration filters",
         ov_mmsi, pct(ov_mmsi),
         "Negligible once confidence and duration filters are applied",
         "Optional; check per MMSI only"),
        ("Fishing-gear transmitters",
         f"{gear:,} events from AIS transmitters classed as fishing gear (GEAR); percentage of all events in the window",
         gear, 100 * gear / len(window),
         "Not vessels; inflate counts",
         "Drop before analysis"),
        ("Vessels without identity record",
         f"{unknown:,} vessel events have no GFW identity record (no vessel class or tonnage)",
         unknown, pct(unknown),
         "Cannot be compared by vessel type; included in totals only",
         "Keep in totals; report separately"),
        ("Unnamed port ids",
         f"{len(unnamed_ids)} start port ids without a place name carry {pct(unnamed_mask.sum()):.1f}% of events "
         "(e.g. idn-idn-189 = Batam Centre ferry terminal)",
         int(unnamed_mask.sum()), pct(unnamed_mask.sum()),
         "Subsets defined by port names miss these events",
         "Map unnamed ids to places before subsetting"),
        ("Vessel-class mismatch",
         f"{large_share.get('Other', 0):.1f}% of Singapore visits by ships of at least 5,000 GT are classed OTHER by GFW "
         f"({large_share.get('Cargo', 0):.1f}% CARGO/BUNKER/CARRIER)",
         int((large["ship_group"] == "Other").sum()), np.nan,
         "Understates the cargo class and inflates the 'Other' class relative to MPA vessel types",
         "Compare totals, or reclassify large OTHER vessels before type-level comparisons"),
        ("Month-specific surges in detected vessels",
         f"Visits by 'Other' vessels in Singapore surged in "
         f"{' and '.join(pd.to_datetime(surges.index).strftime('%B %Y'))} "
         f"({' and '.join(f'{x:,}' for x in surges['events'])} visits by "
         f"{' and '.join(f'{x:,}' for x in surges['vessels'])} distinct vessels, against a median of "
         f"{other_m['events'].median():,.0f} visits by {other_m['vessels'].median():,.0f} vessels); MPA shows no matching rise",
         int(surges["events"].sum()), np.nan,
         "Spurious month-to-month changes; weak change correlation for the 'Other' class",
         "Flag months with robust z > 3.5 before trend analysis"),
        ("Month assignment in UTC",
         f"{pct(shift):.2f}% of events change month when start times are converted from UTC to local time (UTC+8)",
         int(shift), pct(shift),
         "Small shifts at month boundaries",
         "Aggregate by local start time"),
    ]
    cat = pd.DataFrame(catalog, columns=["artifact", "evidence", "n_events", "pct_events", "impact", "handling"])
    cat.to_csv(config.TABLE_DIR / "tbl4_artifact_catalog.csv", index=False)
    pd.set_option("display.width", 250, "display.max_colwidth", 140)
    print(cat[["artifact", "pct_events", "evidence"]].to_string(index=False))
    print(dc.round(2).to_string())
    print(lg.round(2).to_string())
    print("unnamed ids:", unnamed_ids.head(6).to_dict())

    record_numbers("artifact_diagnostics.py", {
        "rq3.n_artifacts": (len(cat), "{:,}"),
        "rq3.intermediate_dup_pct": (inter_pid, "{:.2f}%"),
        "rq3.intermediate_dup_xy_pct": (inter_xy, "{:.1f}%"),
        "rq3.over720_pct": (pct(long.sum()), "{:.2f}%"),
        "rq3.over720_same_anchorage_pct": (long_same_pid, "{:.1f}%"),
        "rq3.over720_same_xy_pct": (long_same_xy, "{:.1f}%"),
        "rq3.conf2_pct": (pct((v["confidence"] == 2).sum()), "{:.2f}%"),
        "rq3.conf2_median_dur_h": (dc.loc[2, "median"], "{:.1f} h"),
        "rq3.conf3_median_dur_h": (dc.loc[3, "median"], "{:.1f} h"),
        "rq3.conf3_pct": (pct((v["confidence"] == 3).sum()), "{:.2f}%"),
        "rq3.conf3_over720_pct": (dc.loc[3, "pct_over_720h"], "{:.1f}%"),
        "rq3.large_n_events": (len(large), "{:,}"),
        "rq3.large_other_pct": (large_share.get("Other", 0.0), "{:.1f}%"),
        "rq3.large_cargo_pct": (large_share.get("Cargo", 0.0), "{:.1f}%"),
        "rq3.conf4_median_dur_h": (dc.loc[4, "median"], "{:.1f} h"),
        "rq3.conf2_over720_pct": (dc.loc[2, "pct_over_720h"], "{:.1f}%"),
        "rq3.conf4_over720_pct": (dc.loc[4, "pct_over_720h"], "{:.1f}%"),
        "rq3.over720_passenger_pct": (lg.loc["Passenger", "pct_over_720h"], "{:.1f}%"),
        "rq3.over720_other_pct": (lg.loc["Other", "pct_over_720h"], "{:.1f}%"),
        "rq3.over720_cargo_pct": (lg.loc["Cargo", "pct_over_720h"], "{:.1f}%"),
        "rq3.over720_unknown_pct": (lg.loc["Unknown", "pct_over_720h"], "{:.1f}%"),
        "rq3.cross_country_pct_raw": (pct(cross.sum()), "{:.1f}%"),
        "rq3.cross_country_anchorage_only_pct": (cross_ff, "{:.1f}%"),
        "rq3.mmsi_multi_vesselid_n": (len(multi), "{:,}"),
        "rq3.mmsi_multi_vesselid_pct": (100 * len(multi) / len(per_mmsi), "{:.1f}%"),
        "rq3.overlap_vesselid_n": (ov_vid, "{:,}"),
        "rq3.overlap_mmsi_pct_raw": (pct(ov_mmsi), "{:.2f}%"),
        "rq3.overlap_mmsi_pct_baseline": (100 * ov_mmsi_f / len(filt), "{:.3f}%"),
        "rq3.gear_events_n": (gear, "{:,}"),
        "rq3.gear_pct_all": (100 * gear / len(window), "{:.2f}%"),
        "rq3.unknown_identity_events_pct": (pct(unknown), "{:.1f}%"),
        "rq3.loc_inter_max_m": (loc_inter_max, "{:.0f} m"),
        "rq3.unnamed_port_ids_n": (len(unnamed_ids), "{:,}"),
        "rq3.unnamed_port_events_pct": (pct(unnamed_mask.sum()), "{:.1f}%"),
        "rq3.other_surge_months": (" and ".join(pd.to_datetime(surges.index).strftime("%B %Y")), "{}"),
        "rq3.other_surge_vessels": (" and ".join(f"{x:,}" for x in surges["vessels"]), "{}"),
        "rq3.other_surge_events": (" and ".join(f"{x:,}" for x in surges["events"]), "{}"),
        "rq3.other_median_vessels": (float(other_m["vessels"].median()), "{:,.0f}"),
        "rq3.other_median_events": (float(other_m["events"].median()), "{:,.0f}"),
    })


if __name__ == "__main__":
    main()
