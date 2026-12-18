# External validation of Global Fishing Watch port visit events in the Singapore Strait

Code and derived data for the article

> N. Susanto, D. Trisnawarman and H. Hugeng, "External Validation and Cleaning-Rule Sensitivity of Global Fishing Watch
> Port Visit Events in the Singapore Strait," *International Journal of Advanced Computer Science and Applications
> (IJACSA)*, 2026. Accepted; volume, issue, pages and DOI will be added on publication.

The study compares monthly Global Fishing Watch (GFW) port visit events in the Singapore Strait, January 2021 to
July 2026, with vessel arrival statistics of the Maritime and Port Authority of Singapore (MPA) and with
terminal-level call reports of BP Batam, after separating calendar effects, the post-pandemic recovery of ferry
traffic and shifts in vessel mix. It then measures how event volume, visit duration and agreement with MPA change
across 48 data-cleaning configurations, and catalogues structural artifacts in the events with a default handling
rule for each.

Powered by Global Fishing Watch.

## Contents

| Folder | Content |
|---|---|
| `scripts/` | The pipeline. `config.py` holds every methodological setting (study window, ferry-recovery break, decomposition periods, cleaning grid, vessel-type mapping, bootstrap settings, random seed), `common.py` the shared cleaning and matching rules, and `run_all.py` runs all steps in order. `fetch_gfw_port_visits.py` and `fetch_gfw_vessel_identity.py` download the GFW data again. |
| `tests/` | Unit tests on synthetic data; they need neither the GFW files nor network access. |
| `data/` | SHA-256 manifest of the 68 analysed GFW files, MPA series, the transcribed BP Batam tables, the facility and holiday reference files, and the derived monthly series. `data/README.md` describes every file and its licence. |
| `outputs/` | `numbers.json` (every result reported in the article, each with the script that produced it), `tables/` (among them `rq2_grid_results.csv`, the results of all 48 cleaning configurations) and `figures/` (PDF, PNG, TIFF, and the plotted data as .xlsx). `outputs/README.md` describes every table and names the table, figure or section of the article it belongs to. |

The raw GFW files are not included, in line with their licence; the two download scripts retrieve them again.
Comments and console messages in the analysis scripts are in Indonesian, the first author's working language; this
README, `data/README.md` and the download scripts are in English.

### Figures and the article

| File in `outputs/figures/` | Article |
|---|---|
| `fig1_study_area` | Fig. 1 |
| (none) | Fig. 2, research stages: a diagram drawn by the authors |
| `fig2_monthly_series` | Fig. 3 |
| `fig3_bland_altman` | Fig. 4 |
| `fig4_batam` | Fig. 5 |
| `fig6_tradeoff` | Fig. 6 |
| `fig5_grid_heatmap`, `figA1_grid_heatmap_all` | Not in the article: the 48 configurations as heat maps |

## Reproducing the analysis

1. **Software.** Python 3.11 or later (developed with 3.14.3 on Windows 10). Install the library versions used:
   `python -m pip install -r requirements.txt`. `pdftotext` must be on the PATH for the BP Batam reports; the
   analysis used Xpdf's pdftotext 4.00 (it comes with Git for Windows). Other versions, such as Poppler's, can lay
   out the text differently, which the extraction checks of `extract_bpbatam_tables.py` would report.

2. **GFW data.** Register for a free API token at <https://globalfishingwatch.org/our-apis/>, then download the port
   visit events and the vessel identities into a folder outside the repository (PowerShell shown; in bash use
   `export NAME=value`):

   ```powershell
   $env:GFW_API_TOKEN = "<your token>"
   python scripts/fetch_gfw_port_visits.py --out D:/gfw_raw          # one request per day, 2021-01-01 to 2026-08-23
   python scripts/fetch_gfw_vessel_identity.py --out D:/gfw_raw      # one request per vessel; may take more than a day
   $env:PAPER_A_RAW_ROOT = "D:/gfw_raw"
   ```

   Both scripts can be stopped and run again; they continue where they stopped. They request dataset version 4
   (`public-global-port-visits-events:v4.0`, `public-global-vessel-identity:v4.0`), the version analysed: the
   snapshot was downloaded on 22–23 August 2026 with the alias `:latest`, which pointed to version 4 until GFW
   moved it to version 5 on 21 October 2026. Add `--dry-run` to see the requests without sending them. Neither
   script writes into a folder holding a frozen file (one whose SHA-256 is in `data/raw/gfw/MANIFEST.csv`). Step 5
   freezes your own download, so to resume a download after a pipeline run, first restore the manifest with
   `git checkout data/raw/gfw/MANIFEST.csv`.

3. **Check the GFW files.** `python scripts/freeze_gfw_dataset.py --verify` compares your files with the SHA-256
   checksums in `data/raw/gfw/MANIFEST.csv`. A new download will not match byte for byte, because rows are written in
   a different order and GFW updates visits that were still open in August 2026, so compare the row counts per month
   in the manifest as well. See `data/README.md` for the vessel identities.

4. **Other inputs.** The MPA series, the transcribed BP Batam tables, the facility reference and the Singapore
   public holidays are included. Two inputs must be downloaded:
   - the eight BP Batam reports listed in `data/external/bpbatam/SUMBER.csv`, saved under the names in its column
     `berkas` in `data/external/bpbatam/pdf/`:

     ```powershell
     Import-Csv data/external/bpbatam/SUMBER.csv | ForEach-Object {
         Invoke-WebRequest $_.url_asal -OutFile "data/external/bpbatam/pdf/$($_.berkas)" }
     ```

   - Natural Earth *Admin 0 – Countries*, 1:10m (version 5.1.1 was used), from
     <https://www.naturalearthdata.com/downloads/10m-cultural-vectors/>, saved as
     `data/external/naturalearth/ne_10m_admin_0_countries.zip`.

   `python scripts/download_mpa_vessel_arrivals.py` downloads the MPA series again; later releases may revise them.

5. **Run.** `python scripts/run_all.py` runs the pipeline in order: freeze (it rewrites `data/raw/gfw/MANIFEST.csv`
   for your files, so `git diff` shows any difference from the analysed snapshot), BP Batam tables, GFW monthly
   series, external validation, sensitivity grid, artifact diagnostics, integrity checks, cargo-gap diagnostics,
   counting-noise ceiling, holdout validation of the cleaning rules, figures, and a final checksum check. It
   rewrites `data/processed/` and `outputs/`, including `outputs/numbers.json`, and takes about 8 minutes on a
   Windows laptop. The numbers of the dataset-version check (`gfwver.*` in `numbers.json`) come from
   `scripts/check_gfw_version.py`, which downloads three days for each dataset version with your token and is run
   separately.

   Check on 18 December 2026: run from this repository on the analysed snapshot, the pipeline reproduced every
   value it writes to `outputs/numbers.json`, every file in `outputs/tables/` and `data/processed/`, and the PNG
   and TIFF figures, byte for byte; the PDF and XLSX figure files differ only in their embedded creation time.

6. **Tests.** `python -m unittest discover -s tests`.

## Citation

Please cite the article (above). `CITATION.cff` gives the same reference for GitHub's "Cite this repository" button.

## Licence

Code (`scripts/`, `tests/`): MIT, see `LICENSE`. Data derived from GFW and data compiled by the authors (`data/`,
`outputs/`): CC BY-NC 4.0. MPA series and Singapore public holidays: Singapore Open Data Licence version 1.0.
Details and attribution statements are in `data/README.md`.

## Notes

As declared in the article, the analysis code was written and run with the help of a generative AI model
(Claude, Anthropic) under the direction of the first author, and the authors reviewed all AI-assisted code.
Questions and corrections are welcome as GitHub issues; the corresponding author's address is given in the article.
