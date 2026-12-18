"""
Download Global Fishing Watch (GFW) vessel identities for every vessel_id in the downloaded port visit events.

For each vessel_id in <OUT>/output/*/*/port_visits.csv (the most frequent vessels first) the script requests
GET /v3/vessels/{vessel_id}?dataset=public-global-vessel-identity:v4.0 and writes one row to <OUT>/dim_vessel.csv,
the file the pipeline reads (config.GFW_VESSEL_FILE). The fields, and the order in which identity sources are tried
(combined sources, then self-reported AIS, then registry), are those of the script that produced the analysed
file. The pipeline uses shiptype and tonnageGt; vessels without a row get the shiptype UNKNOWN.

Note on the analysed file: it has rows for 81,181 vessel ids (81,175 found and 6 not found in the identity
dataset, see data/raw/gfw/FREEZE_SUMMARY.json), whereas the events contain 82,130 vessel ids. The other 949 vessels
were therefore treated as vessels without identity. A complete new download includes them, which can move some
events from the unknown group to a vessel type.

Usage (from the repository root, after fetch_gfw_port_visits.py):
    PowerShell:  $env:GFW_API_TOKEN = "<token>"
                 python scripts/fetch_gfw_vessel_identity.py --out D:/gfw_raw
    bash:        export GFW_API_TOKEN="<token>"
                 python scripts/fetch_gfw_vessel_identity.py --out ~/gfw_raw
    Preview without a token or network access:  --dry-run

There is one request per vessel and the API limits the number of requests per day, so a complete run can take
more than one day. The script can be stopped and run again at any time: vessels already in dim_vessel.csv (status
FOUND or NOT_FOUND) are skipped, and vessels that failed (network errors, rate limit after retries) are not written
and are retried on the next run. The script refuses to write next to a frozen snapshot (a folder whose output/
holds a file with the same SHA-256 as a file in data/raw/gfw/MANIFEST.csv). The token is read only from the environment variable
GFW_API_TOKEN and is never written to disk.

Licence of the downloaded data: CC BY-NC 4.0, attribution "Powered by Global Fishing Watch". Do not redistribute
the raw files.
"""

import argparse
import csv
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import requests

from fetch_gfw_port_visits import guard_frozen

BASE_URL = "https://gateway.api.globalfishingwatch.org/v3/vessels"
DEFAULT_DATASET = "public-global-vessel-identity:v4.0"
TIMEOUT, RETRIES, BACKOFF = 30, 5, 2      # seconds; backoff 2, 4, 8, 16 s
DEFAULT_WORKERS = 4

# Columns of dim_vessel.csv, in the order of the analysed file
CSV_FIELDS = [
    "vessel_id", "ssvid", "shipname", "flag", "shiptype", "geartype", "imo", "callsign", "owner",
    "lengthMeters", "tonnageGt", "enginePowerKw", "transmissionDateFrom", "transmissionDateTo",
    "messagesCounter", "positionsCounter", "status", "dataset_version",
]


class Unauthorized(Exception):
    """The API rejected the token (HTTP 401)."""


def vessel_ids_by_frequency(out):
    """All vessel ids in the downloaded events, most frequent first (ties by id)."""
    files = sorted((Path(out) / "output").glob("*/*/port_visits.csv"))
    if not files:
        raise SystemExit(f"No port_visits.csv under {Path(out) / 'output'}. Run fetch_gfw_port_visits.py first.")
    counts = Counter()
    for f in files:
        with open(f, encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                vid = (row.get("vessel_id") or "").strip()
                if vid:
                    counts[vid] += 1
    return [vid for vid, _ in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))]


def done_ids(path):
    """Vessel ids already answered by the API (found or not found) in an existing dim_vessel.csv."""
    if not Path(path).exists():
        return set()
    with open(path, encoding="utf-8", newline="") as f:
        return {r["vessel_id"] for r in csv.DictReader(f) if r.get("status") in ("FOUND", "NOT_FOUND")}


def empty_record(vessel_id, dataset, status="NOT_FOUND"):
    row = dict.fromkeys(CSV_FIELDS)
    row.update(vessel_id=vessel_id, status=status, dataset_version=dataset)
    return row


def flatten_vessel(vessel_id, payload, dataset, status="FOUND"):
    """One API response -> one row of dim_vessel.csv (same rules as the script behind the analysed file)."""
    self_infos = payload.get("selfReportedInfo") or []
    self_info = self_infos[0] if self_infos else {}
    reg_infos = payload.get("registryInfo") or []
    reg_info = reg_infos[0] if reg_infos else {}
    reg_owners = payload.get("registryOwners") or []
    owner_names = "; ".join([o.get("name") for o in reg_owners if o.get("name")]) if reg_owners else None
    comb_sources = payload.get("combinedSourcesInfo") or []
    comb_info = comb_sources[0] if comb_sources else {}

    # shiptype: combined sources -> self-reported -> registry -> latest self-reported year
    shiptype = None
    st_list = comb_info.get("shiptypes") or comb_info.get("shipTypes")
    if st_list and isinstance(st_list, list):
        shiptype = st_list[0].get("name")
    if not shiptype:
        shiptype = self_info.get("shiptype") or reg_info.get("shiptype")
    if not shiptype and self_info.get("shiptypesByYear"):
        yearly = self_info["shiptypesByYear"]
        if yearly and isinstance(yearly, list):
            shiptype = yearly[-1].get("shiptype")

    # geartype: combined sources -> self-reported -> registry
    geartype = None
    gt_list = comb_info.get("geartypes") or comb_info.get("gearTypes")
    if gt_list and isinstance(gt_list, list):
        geartype = gt_list[0].get("name")
    if not geartype:
        geartype = self_info.get("geartype") or reg_info.get("geartype")

    return {
        "vessel_id": vessel_id,
        "ssvid": self_info.get("ssvid") or reg_info.get("ssvid"),
        "shipname": self_info.get("shipname") or reg_info.get("shipname"),
        "flag": self_info.get("flag") or reg_info.get("flag"),
        "shiptype": shiptype,
        "geartype": geartype,
        "imo": self_info.get("imo") or reg_info.get("imo"),
        "callsign": self_info.get("callsign") or reg_info.get("callsign"),
        "owner": owner_names,
        "lengthMeters": reg_info.get("lengthM") or reg_info.get("lengthMeters"),
        "tonnageGt": reg_info.get("tonnageGt"),
        "enginePowerKw": reg_info.get("enginePowerKw"),
        "transmissionDateFrom": self_info.get("transmissionDateFrom"),
        "transmissionDateTo": self_info.get("transmissionDateTo"),
        "messagesCounter": self_info.get("messagesCounter"),
        "positionsCounter": self_info.get("positionsCounter"),
        "status": status,
        "dataset_version": payload.get("dataset") or dataset,
    }


def get_vessel(session, token, vessel_id, dataset, sleep=time.sleep):
    """JSON of one vessel, or None if the identity dataset does not know it (HTTP 404)."""
    url = f"{BASE_URL}/{vessel_id}"
    headers = {"Authorization": f"Bearer {token}"}
    for attempt in range(1, RETRIES + 1):
        try:
            resp = session.get(url, headers=headers, params={"dataset": dataset}, timeout=TIMEOUT)
        except (requests.exceptions.Timeout, requests.exceptions.ConnectionError):
            if attempt == RETRIES:
                raise
            sleep(BACKOFF * 2 ** (attempt - 1))
            continue
        if resp.status_code == 404:
            return None
        if resp.status_code == 401:
            raise Unauthorized("HTTP 401: the API rejected the token in GFW_API_TOKEN")
        if resp.status_code == 429 and attempt < RETRIES:
            retry_after = (resp.headers.get("Retry-After") or "").strip()
            sleep(float(retry_after) + 1.5 if retry_after.isdigit() else BACKOFF * 2 ** (attempt - 1))
            continue
        resp.raise_for_status()
        return resp.json()
    raise requests.exceptions.RetryError(f"{vessel_id}: no answer after {RETRIES} attempts")


def fetch_one(session, token, vessel_id, dataset):
    payload = get_vessel(session, token, vessel_id, dataset)
    return empty_record(vessel_id, dataset) if payload is None else flatten_vessel(vessel_id, payload, dataset)


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Download GFW vessel identities for the downloaded port visits.")
    ap.add_argument("--out", required=True, type=Path,
                    help="the folder given to fetch_gfw_port_visits.py; dim_vessel.csv is written there")
    ap.add_argument("--dataset", default=DEFAULT_DATASET, help=f"identity dataset (default {DEFAULT_DATASET})")
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS,
                    help=f"parallel requests (default {DEFAULT_WORKERS})")
    ap.add_argument("--limit", type=int, help="only the first N vessels still to do (most frequent first)")
    ap.add_argument("--dry-run", action="store_true", help="print the plan; no token or network needed")
    return ap.parse_args(argv)


def main(argv=None):
    a = parse_args(argv)
    out_csv = a.out / "dim_vessel.csv"
    ids = vessel_ids_by_frequency(a.out)
    done = done_ids(out_csv)
    todo = [v for v in ids if v not in done]
    if a.limit is not None:
        todo = todo[:a.limit]
    print(f"{len(ids):,} vessel ids in the events, {len(done):,} already in {out_csv.name}, {len(todo):,} to request "
          f"from {a.dataset}")
    if a.dry_run:
        for vid in todo[:3]:
            print(f"  GET {BASE_URL}/{vid}?dataset={a.dataset}")
        return 0
    if not todo:
        return 0
    token = os.environ.get("GFW_API_TOKEN")
    if not token:
        raise SystemExit('Set the environment variable GFW_API_TOKEN first (PowerShell: $env:GFW_API_TOKEN = "<token>").')
    guard_frozen(a.out)       # never append to the identity file next to a frozen snapshot

    write_header = not out_csv.exists()
    status, failed = Counter(), []
    session = requests.Session()
    with open(out_csv, "a", encoding="utf-8", newline="") as fh, \
            ThreadPoolExecutor(max_workers=max(1, a.workers)) as pool:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        if write_header:
            writer.writeheader()
        futures = {pool.submit(fetch_one, session, token, vid, a.dataset): vid for vid in todo}
        for i, fut in enumerate(as_completed(futures), 1):
            vid = futures[fut]
            try:
                row = fut.result()
            except Unauthorized as exc:
                pool.shutdown(wait=False, cancel_futures=True)
                raise SystemExit(str(exc))
            except (requests.RequestException, ValueError) as exc:
                failed.append(vid)
                print(f"  {vid}: failed ({exc.__class__.__name__}); retried on the next run")
                continue
            writer.writerow(row)
            fh.flush()
            status[row["status"]] += 1
            if i % 500 == 0 or i == len(todo):
                print(f"[{i:,}/{len(todo):,}] found {status['FOUND']:,}, not found {status['NOT_FOUND']:,}, "
                      f"failed {len(failed):,}")

    if failed:
        print(f"\n{len(failed):,} vessel(s) failed. Run the same command again to retry them.")
        return 1
    print(f"\nDone: {out_csv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
