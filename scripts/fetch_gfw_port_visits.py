"""
Download Global Fishing Watch (GFW) port visit events for the study polygon, one UTC day per request.

The requests are those behind the analysed snapshot: Events API v3 (POST /v3/events), the study polygon
(config.POLYGON), startDate = the day and endDate = the next day. The API also returns events that only
overlap the day, so only events that START on the requested day (UTC) are kept. Each day is appended to a
monthly file in the layout the pipeline reads (config.GFW_RAW_DIR):

    <OUT>/output/<YYYY>/<MM>/port_visits.csv       one row per event, same columns as the analysed files
    <OUT>/output/<YYYY>/<MM>/.completed_days.txt   days already downloaded (used to resume and by the manifest)

Then point the pipeline at <OUT> with the environment variable PAPER_A_RAW_ROOT and download the vessel
identities with fetch_gfw_vessel_identity.py.

Dataset version. The analysed snapshot was downloaded on 22-23 August 2026 with the alias ":latest", which at
that time pointed to version 4 of the GFW datasets (port visits computed with the v3.1 method). ":latest" moved
to version 5 on 21 October 2026, so the default here is the explicit version ":v4.0". GFW may revise or retire
dataset versions, and visits that were still open in August 2026 have since been closed, so a new download can
differ from the analysed one. Compare the row counts with data/raw/gfw/MANIFEST.csv; the SHA-256 checksums
(python scripts/freeze_gfw_dataset.py --verify) also differ whenever only the row order differs.

Usage (from the repository root; get a token at https://globalfishingwatch.org/our-apis/):
    PowerShell:  $env:GFW_API_TOKEN = "<token>"
                 python scripts/fetch_gfw_port_visits.py --out D:/gfw_raw
    bash:        export GFW_API_TOKEN="<token>"
                 python scripts/fetch_gfw_port_visits.py --out ~/gfw_raw
    Preview the requests without a token or network access:  --dry-run

Defaults: --start 2021-01-01 --end 2026-08-23 (the days requested for the analysed snapshot; the analysis uses
January 2021 to July 2026) and --version v4.0. The script can be stopped and run again at any time: completed days
are skipped and events already in a monthly file are not written twice. It refuses to write into a folder that
holds a frozen file (same SHA-256 as a file in data/raw/gfw/MANIFEST.csv). The token is read only from the
environment variable GFW_API_TOKEN and is never written to disk.

Licence of the downloaded data: CC BY-NC 4.0, attribution "Powered by Global Fishing Watch". Do not redistribute
the raw files.
"""

import argparse
import csv
import hashlib
import os
import sys
from datetime import date, timedelta
from pathlib import Path

import requests

import config
from check_gfw_version import CSV_FIELDS, DatasetUnavailable, fetch_day, flatten_event, keep_day, request_body

DEFAULT_START = "2021-01-01"
DEFAULT_END = "2026-08-23"
DEFAULT_VERSION = "v4.0"
MANIFEST = config.GFW_MANIFEST_DIR / "MANIFEST.csv"
PROGRESS_NAME = ".completed_days.txt"


def day_list(start, end):
    """All days from start to end (inclusive) as ISO strings."""
    first, last = date.fromisoformat(start), date.fromisoformat(end)
    if last < first:
        raise ValueError(f"--end {end} is before --start {start}")
    return [(first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1)]


def month_dir(out, day):
    return Path(out) / "output" / day[:4] / day[5:7]


def completed_days(out, day):
    """Days already downloaded in the month of `day`."""
    path = month_dir(out, day) / PROGRESS_NAME
    if not path.exists():
        return set()
    return {ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()}


def ids_in_file(path):
    """Event ids already written to a monthly file (so a day interrupted after writing is not duplicated)."""
    if not path.exists():
        return set()
    with open(path, encoding="utf-8", newline="") as f:
        return {row["id"] for row in csv.DictReader(f)}


def append_day(out, day, entries, known_ids):
    """Append the events of one day to its monthly file, then record the day as completed.

    known_ids is the set of ids already in that monthly file; it is updated in place. Returns the number of
    rows written.
    """
    folder = month_dir(out, day)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "port_visits.csv"
    new = [e for e in entries if e.get("id") not in known_ids]
    write_header = not path.exists()
    with open(path, "a", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        writer.writerows(flatten_event(e) for e in new)
    known_ids.update(e.get("id") for e in new)
    with open(folder / PROGRESS_NAME, "a", encoding="utf-8") as f:
        f.write(day + "\n")
    return len(new)


def sha256(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(chunk), b""):
            h.update(block)
    return h.hexdigest()


def guard_frozen(out, manifest=None):
    """Stop if <out>/output holds a file with a checksum in the manifest, so frozen files are never appended to.

    The manifest describes the analysed snapshot, or the user's own download once run_all.py has frozen it."""
    manifest = MANIFEST if manifest is None else manifest
    if not Path(manifest).exists():
        return
    with open(manifest, encoding="utf-8", newline="") as f:
        frozen = list(csv.DictReader(f))
    for row in frozen:
        path = Path(out) / "output" / row["file"]
        if path.exists() and path.stat().st_size == int(row["bytes"]) and sha256(path) == row["sha256"]:
            raise SystemExit(f"{path} has the same SHA-256 as a frozen file in {Path(manifest).name}, so nothing is "
                             "written to this folder. If it is your own download, frozen when run_all.py rewrote the "
                             "manifest, restore the manifest first (git checkout data/raw/gfw/MANIFEST.csv); "
                             "otherwise start a new download in an empty folder.")


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Download GFW port visit events for the study polygon.")
    ap.add_argument("--out", required=True, type=Path,
                    help="folder for the download (files go to <out>/output/<YYYY>/<MM>/); use it as PAPER_A_RAW_ROOT")
    ap.add_argument("--start", default=DEFAULT_START, help=f"first day, YYYY-MM-DD (default {DEFAULT_START})")
    ap.add_argument("--end", default=DEFAULT_END, help=f"last day, YYYY-MM-DD, inclusive (default {DEFAULT_END})")
    ap.add_argument("--version", default=DEFAULT_VERSION,
                    help=f"dataset version of public-global-port-visits-events (default {DEFAULT_VERSION})")
    ap.add_argument("--dry-run", action="store_true", help="print the planned requests; no token or network needed")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    todo = [d for d in day_list(a.start, a.end) if d not in completed_days(a.out, d)]
    print(f"{len(todo)} day(s) to download, {a.start} to {a.end}, "
          f"dataset public-global-port-visits-events:{a.version}, output {a.out / 'output'}")
    if a.dry_run:
        for d in todo[:3]:
            print(f"  POST /v3/events {request_body(a.version, d)}")
        if len(todo) > 3:
            print(f"  ... and {len(todo) - 3} more day(s)")
        return 0
    token = os.environ.get("GFW_API_TOKEN")
    if not token:
        raise SystemExit('Set the environment variable GFW_API_TOKEN first (PowerShell: $env:GFW_API_TOKEN = "<token>").')
    guard_frozen(a.out)

    failed, ids_cache = [], {}
    for i, d in enumerate(todo, 1):
        try:
            _, entries = fetch_day(token, a.version, d)
        except DatasetUnavailable as exc:
            raise SystemExit(f"The API does not serve this dataset version: {exc}")
        except requests.RequestException as exc:
            print(f"[{i}/{len(todo)}] {d}: failed ({exc.__class__.__name__}: {exc}); re-run later to retry")
            failed.append(d)
            continue
        month = d[:7]
        if month not in ids_cache:
            ids_cache = {month: ids_in_file(month_dir(a.out, d) / "port_visits.csv")}
        kept = keep_day(entries, d)
        written = append_day(a.out, d, kept, ids_cache[month])
        print(f"[{i}/{len(todo)}] {d}: {written} events (API returned {len(entries)}, "
              f"{len(entries) - len(kept)} started on another day)")

    if failed:
        print(f"\n{len(failed)} day(s) failed: {', '.join(failed)}. Run the same command again to retry them.")
        return 1
    print(f"\nDone. Set PAPER_A_RAW_ROOT={a.out} and run fetch_gfw_vessel_identity.py --out {a.out} next.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
