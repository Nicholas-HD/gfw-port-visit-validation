# Data

This folder holds everything the analysis needs except the raw Global Fishing Watch (GFW) files, the BP Batam
report PDFs and the Natural Earth coastlines, which you download yourself (see the main README). Results are in
`../outputs/`. Column names and labels are as written by the pipeline; a few are in Indonesian and are explained
below.

## Contents and licences

| Path | Content | Produced by | Licence |
|---|---|---|---|
| `raw/gfw/MANIFEST.csv` | One row per monthly GFW file analysed (68 files, January 2021 to August 2026): SHA-256, size, rows, first and last event start, days completed, time the file was written | `scripts/freeze_gfw_dataset.py` | CC BY-NC 4.0 |
| `raw/gfw/FREEZE_SUMMARY.json` | Summary of the snapshot: polygon, totals, extraction window, identity versions | same | CC BY-NC 4.0 |
| `raw/gfw_versi_cek/MANIFEST.csv` | SHA-256 of the files downloaded in November 2026 for the dataset-version check (three days; versions 5.0, 4.0, 3.1 and 3.0) | `scripts/check_gfw_version.py` | CC BY-NC 4.0 |
| `external/mpa/` | MPA monthly vessel arrivals (>75 GT): total, by vessel type, tankers by type; `mpa_provenance.json` gives dataset ids, URLs and retrieval dates | `scripts/download_mpa_vessel_arrivals.py` | Singapore Open Data Licence v1.0 |
| `external/holidays/sg_public_holidays.csv` | Singapore public holidays 2020–2027 (date, name) | Ministry of Manpower datasets on data.gov.sg, compiled by the authors; access dates were not recorded | Singapore Open Data Licence v1.0 |
| `external/bpbatam/SUMBER.csv` | The eight BP Batam reports used: file name, title, period, original URL, download date (`tanggal_unduh`), note (`catatan`) | authors | CC BY-NC 4.0 |
| `external/bpbatam/transcribed_calls.csv` | Transcription of the 11 call tables (cargo and passenger calls by terminal) that six of the reports contain only as images; one row per terminal plus total rows | authors, with AI assistance; checked by `scripts/extract_bpbatam_tables.py` against total rows and adjacent editions, and by hand against the report images for every total row and every Batam Centre row (see below) | CC BY-NC 4.0 |
| `external/bpbatam/reentry/transcribed_calls_reentry_TEMPLATE.csv` | Blank template for an independent re-entry of the same tables; save a filled copy as `transcribed_calls_reentry.csv` and run `scripts/compare_bpbatam_reentry.py` | `compare_bpbatam_reentry.py --make-template` | CC BY-NC 4.0 |
| `external/reference/port_facility_reference.csv` | 96 port facilities in Singapore, Batam and nearby (name, coordinates, type) used to match docked visits to terminals; the `source` column names the source of each coordinate (mostly MPA Singapore Port Information 2025) | authors | CC BY-NC 4.0 |
| `processed/*.csv` | Derived series written by the pipeline (next table) | pipeline | CC BY-NC 4.0 |

Files you add yourself (not redistributed): `external/bpbatam/pdf/` (the eight report PDFs listed in
`SUMBER.csv`), `external/naturalearth/ne_10m_admin_0_countries.zip` (public domain), and the raw GFW files outside
the repository (`PAPER_A_RAW_ROOT`).

## Derived series (`processed/`)

All are aggregates: no file holds individual GFW events.

| File | Content |
|---|---|
| `gfw_monthly.csv` | GFW visits and vessels per month for each cleaning set (`baseline`, `conf4_720`), area (`polygon`, `sgp` = starting at a Singapore port identifier), cross-country rule (`start`, `exclude`, `any`), tonnage filter (`all`, `gt_known_gt75`) and vessel group |
| `rq1_aligned_series.csv` | GFW visits (G) and MPA arrivals (M) per month and series, their ratio and the change in log ratio (d) |
| `gfw_batam_terminal_monthly.csv` | GFW visits per month at Batam facilities, by facility, match quality and ship class (`passenger`, `non_passenger`) |
| `gfw_batam_comparison_monthly.csv` | GFW visits per month for each Batam comparison |
| `bpbatam_terminal_raw.csv` | Every value read from the BP Batam tables (text or transcription), with the report and column it came from |
| `bpbatam_terminal_monthly.csv`, `bpbatam_group_monthly.csv` | BP Batam calls per month by terminal and by terminal group; `source` = `direct` (reported for that month) or `derived` (computed from cumulative totals; not used in the analysis), `n_sources` = number of report values for the month, `spread` = their range |
| `bpbatam_extraction_check.csv` | Checks of the BP Batam extraction (block totals, cross-edition identities); `note` partly in Indonesian |
| `gfw_anchorage_points.csv` | Start anchorages of retained visits with their number of visits (Fig. 1) |
| `dock_point_facility_match.csv` | Unique dock points matched to the nearest facility within 4 km; `facility_match_quality`: `Tunggal` = single candidate, `Jelas` = clear (nearest two differ by at least 0.5 km), `Ambigu` = ambiguous |

## Licences and attribution

- **Global Fishing Watch.** Everything derived from GFW data (`raw/`, `processed/`, `../outputs/`) is shared under
  [CC BY-NC 4.0](https://creativecommons.org/licenses/by-nc/4.0/). Powered by Global Fishing Watch. The raw event and
  identity files are not redistributed; download them with `scripts/fetch_gfw_port_visits.py` and
  `scripts/fetch_gfw_vessel_identity.py`.
- **data.gov.sg.** Contains information from *Vessel Arrivals (>75 GT) Total, Monthly*, *Vessel Arrivals (>75 GT)
  Breakdown, Monthly* and *Tanker Arrivals Breakdown, Monthly* (Maritime and Port Authority of Singapore), accessed on
  15 October 2026, and from the public holiday datasets of the Ministry of Manpower, all from data.gov.sg, which is
  made available under the terms of the
  [Singapore Open Data Licence version 1.0](https://data.gov.sg/open-data-licence).
- **BP Batam.** The call figures come from public performance reports of the Port Directorate of BP Batam
  (batamport.bpbatam.go.id); the PDFs are not redistributed. The transcription is shared under CC BY-NC 4.0.
- **Facility coordinates** were compiled by the authors from the sources named in the file and are shared under
  CC BY-NC 4.0.

## Notes on the GFW snapshot

- **Dataset version.** The events were downloaded on 22–23 August 2026 with the alias
  `public-global-port-visits-events:latest`. `FREEZE_SUMMARY.json` (field `events_dataset_note`, in Indonesian)
  records that the resolved version was not logged at download time. It was established later from the GFW API
  release notes: `:latest` pointed to version 4 (released 26 February 2026; port visits computed with the v3.1
  method) until 21 October 2026, when it moved to version 5. The version check confirms it
  (`../outputs/tables/gfw_version_check.csv`).
- **Vessel identities** (`public-global-vessel-identity`, version 4.0) were downloaded in September 2026 with one
  request per vessel. The identity file has rows for 81,181 of the 82,130 vessel ids in the events; the other 949
  are treated as vessels without identity (shiptype `UNKNOWN`).
- **Month files.** Days were downloaded in parallel and appended as they finished, so rows are not in time order and
  a new download, even with identical content, has different checksums. Compare row counts per month first.

## Notes on the BP Batam transcription

- **Manual check.** In December 2026 the authors compared 74 transcribed cells with the report images: all total
  rows (51 cells in the 11 tables) and all Batam Centre rows (23 cells in the five passenger tables). All matched.
  The other terminal rows were not checked one by one. Because the totals match the images and the terminal rows
  sum to the totals, a single misread value would have been detected, though values swapped between two terminals
  would not.
- **A total that does not add up in the source.** The January 2026 report prints a passenger total of 6,497 calls
  for December 2025, while its terminal rows sum to 6,715. The transcription keeps the printed value, and
  `processed/bpbatam_extraction_check.csv` flags it. The terminal values for that month agree with the
  January–December 2025 report, and the analysis does not use that total.
