# Outputs

Everything here is written by the scripts in `../scripts/` (see `run_all.py`) and derived from the data described in
`../data/README.md`. Derived GFW results are shared under CC BY-NC 4.0. Powered by Global Fishing Watch.

## `numbers.json`

Every number reported in the article, one entry per key: `value` (full precision), `display` (as printed in the
article), `source` (the script that wrote it) and `updated` (UTC time of the run). The prefix of a key names the
analysis: `data`, `filter` and `harm` (data profile, Table II, harmonisation), `rq1`, `rq1b`, `rq1c` (validation against
MPA, BP Batam and the ferry triangulation), `rq2` (cleaning grid), `rq3` (artifact catalogue), `integ` (integrity
checks), `gap` and `recl` (cargo gap and reclassification), `ceil` (counting-noise ceiling), `hold` (holdout
validation), `bpbatam` (BP Batam extraction) and `gfwver` (dataset-version check, written by
`check_gfw_version.py`, which is run separately). The keys `draft.date`, `software.python` and
`software.naturalearth` were written by the authors' manuscript tooling, which is not part of this repository.

## `tables/`

Periods used in several tables: `full` = January 2021 to July 2026 (67 months), `post` = from July 2022, after the
ferry recovery, `post2023` = from January 2023 (sensitivity check). "supporting" marks a table behind a
statement or check that the article does not show as a table. Correlations of month-to-month change are
reported for raw counts (`r_dlog`) and for counts per day (`r_dlog_day`); `_ci_low` and `_ci_high` are 95%
moving-block bootstrap intervals.

| File | In the article | Content |
|---|---|---|
| `tbl2_filter_impact.csv` | Table II | Events removed by each baseline rule, alone (marginal) and in order (sequential) |
| `tbl2_filter_trail.csv` | Table II | Events remaining after each rule in order |
| `tbl3_validation_metrics.csv` | Table III | Agreement of monthly GFW visits with MPA arrivals per vessel group, period and variant |
| `rq1_decomposition.csv` | Table IV | Shift-share decomposition of the change in the aggregate GFW-to-MPA ratio |
| `rq2_factor_effects.csv` | Table V | Mean of each measure at each level of a cleaning factor (main effects) |
| `tbl4_artifact_catalog.csv` | Table VI | Structural artifacts: evidence, events affected, impact, default handling |
| `rq2_grid_results.csv` | Section IV.C, Fig. 6 | All 48 cleaning configurations: event volume, agreement with MPA, visit duration |
| `rq1_piecewise_trends.csv` | Section IV.A, Fig. 4 | Log-ratio trend before and after the July 2022 break (HAC standard errors) |
| `rq1_ratio_by_year.csv` | supporting | Median GFW-to-MPA ratio per year (all vessels) |
| `rq1_conf4_vs_baseline.csv` | Section IV.A | Paired difference in `r_dlog_day`, confidence 4 minus baseline, with bootstrap CI |
| `rq1b_batam_comparisons.csv` | Section IV.B, Fig. 5 | GFW docked visits against BP Batam calls for the three Batam comparisons |
| `rq1b_facility_attribution.csv` | Table VI | GFW visits matched to each Batam terminal group against BP Batam calls (diagnostic) |
| `rq1c_ferry_triangulation.csv`, `rq1c_ferry_periods.csv` | Section IV.B, Fig. 5 | Monthly MPA passenger arrivals, GFW passenger visits and Batam Centre calls, and their correlations per period |
| `rq3_duration_by_confidence.csv` | Table VI | Visit duration per confidence level: n, median, P90, share over 720 h |
| `rq3_long_duration_by_group.csv` | Table VI | Share of visits over 720 h per vessel group |
| `rq3_monthly_other_sgp.csv` | Table VI | Monthly Singapore visits and vessels of GFW class OTHER, with robust z of the monthly count |
| `integrity_daily_counts.csv`, `integrity_low_runs.csv` | Sections III.A, IV.D | Events per UTC day with a rolling-median flag for unusually low days, and the runs of low days with their deficit |
| `integrity_bpbatam_summary.csv` | supporting | Calls and GT in the summary sentences of two BP Batam editions; `ships`: `Barang` = cargo, `Penumpang` = passenger |
| `integrity_bpbatam_derived.csv` | Section IV.B, Fig. 5 | BP Batam months derived from cumulative totals against the mean of the adjacent reported months |
| `cargo_gap_monthly.csv`, `cargo_gap_summary.csv` | Sections III.E, IV.E | Monthly Singapore visits per vessel group before and after cleaning, vessels, visits per vessel, removals, MPA arrivals and ratio |
| `reclass_validation_metrics.csv`, `reclass_piecewise_trends.csv`, `reclass_decomposition.csv` | Section IV.D | Table III metrics, trends and Table IV decomposition after moving OTHER vessels of at least 5,000 GT to Cargo |
| `noise_ceiling.csv` | Section IV.A | Upper bound of `r_dlog_day` if binomial counting noise were the only error |
| `holdout_grid.csv`, `holdout_summary.csv` | Section IV.C | Cleaning configurations chosen on July 2022 to December 2024 and tested on January 2025 to July 2026 |
| `gfw_version_check.csv` | Section III.A | Frozen events against the same three days requested with explicit dataset versions 5.0, 4.0, 3.1 and 3.0 |

## `figures/`

Each figure is saved as PDF (vector), TIFF (600 dpi), PNG (300 dpi) and XLSX (the plotted data). File names follow an
earlier draft order; the main `README.md` lists the matching figure numbers in the article.
