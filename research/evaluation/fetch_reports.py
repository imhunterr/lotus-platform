"""Fetch the public reports behind the real-world evaluation.

Everything lands in research/real-world-reports/, one folder per source. Re-running skips files
that already exist, and SOURCES.json records each file's URL, retrieval date and SHA-256.

Needs network access, so it is not part of `npm run research`.

Usage:  python research/evaluation/fetch_reports.py [--months 12]
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import time
from datetime import date
from html import unescape
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent
REPORTS = ROOT.parent / "real-world-reports"
SOURCES = REPORTS / "SOURCES.json"
TODAY = date.today().isoformat()

FDA_INDEX = "https://api.fda.gov/download.json"
NHS_PACKAGE = "https://opendata.nhsbsa.net/api/3/action/package_show?id=pharmacy-and-appliance-contractor-dispensing-data"
GOVUK = "https://www.gov.uk/api"
MEDICINE_RECALL = re.compile(r"(?i)\bclass [1-3]\b.*\b(medicines?|drug)\b.*\b(recall|alert)|company.led (medicines?|drug)")
POLITE_DELAY = 0.2


def text_of(html: str) -> str:
    """Plain text of an HTML fragment: tags dropped, entities decoded, whitespace collapsed."""
    return re.sub(r"\s+", " ", unescape(re.sub(r"<[^>]+>", " ", html))).strip()


def source_key(path: Path) -> str:
    """Repository-relative key for SOURCES.json, always POSIX-style.

    The tracked SOURCES.json is generated on different operating systems, so keys must not
    depend on the host path separator.
    """
    return path.relative_to(REPORTS).as_posix()


def record(path: Path, url: str) -> None:
    """Adds or updates a file's entry in SOURCES.json: where it came from, when, and its hash."""
    digest = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(1 << 20):
            digest.update(chunk)
    sources = json.loads(SOURCES.read_text()) if SOURCES.exists() else {}
    sources[source_key(path)] = {"url": url, "retrieved": TODAY, "sha256": digest.hexdigest()}
    SOURCES.write_text(json.dumps(dict(sorted(sources.items())), indent=2) + "\n")


def download(url: str, path: Path) -> None:
    """Downloads to a .part file first, so an interrupted download never looks complete."""
    if path.exists():
        if not SOURCES.exists() or source_key(path) not in json.loads(SOURCES.read_text()):
            record(path, url)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, stream=True, timeout=120) as r:
        r.raise_for_status()
        with open(path.with_suffix(".part"), "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    path.with_suffix(".part").rename(path)
    record(path, url)
    print(f"{source_key(path)}: {path.stat().st_size / 1e6:.1f} MB")


def fetch_fda() -> None:
    """The latest bulk export of FDA drug recall (enforcement) reports."""
    entry = requests.get(FDA_INDEX, timeout=60).json()["results"]["drug"]["enforcement"]
    name = f"fda-drug-recall-reports-export-{entry['export_date']}.json.zip"
    download(entry["partitions"][0]["file"], REPORTS / "fda-drug-recall-reports" / name)


def fetch_nhs(months: int) -> None:
    """The last `months` monthly NHS England pharmacy dispensing files."""
    resources = requests.get(NHS_PACKAGE, timeout=60).json()["result"]["resources"]
    monthly = sorted((r for r in resources if re.fullmatch(r"DISPENSING_DATA_\d{6}", r["name"])), key=lambda r: r["name"])
    for r in monthly[-months:]:
        stamp = r["name"][-6:]
        download(r["url"], REPORTS / "nhs-england-pharmacy-dispensing" / f"nhs-pharmacy-dispensing-{stamp[:4]}-{stamp[4:]}.csv")


def fetch_mhra() -> None:
    """Every MHRA medicine recall or defect notice on GOV.UK, one JSON line each, fetched politely."""
    path = REPORTS / "mhra-uk-medicine-recalls" / f"mhra-medicine-recalls-{TODAY}.jsonl"
    if path.exists():
        return
    links, start = [], 0
    while True:
        page = requests.get(f"{GOVUK}/search.json", timeout=60, params={
            "filter_format": "medical_safety_alert", "fields": "link,title", "count": 1000, "start": start}).json()
        links += [r for r in page["results"] if MEDICINE_RECALL.search(r["title"])]
        start += 1000
        if start >= page["total"]:
            break
    print(f"MHRA: {len(links)} medicine recall and defect notices")
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w") as f:
        for hit in links:
            r = requests.get(f"{GOVUK}/content{hit['link']}", timeout=60)
            if r.status_code == 200:
                d = r.json()
                details = d.get("details", {})
                body = details.get("body", "")
                f.write(json.dumps({
                    "title": d.get("title"), "url": f"https://www.gov.uk{hit['link']}",
                    "alert_type": details.get("metadata", {}).get("alert_type"),
                    "issued": details.get("metadata", {}).get("issued_date"),
                    "body": text_of(body if isinstance(body, str) else json.dumps(body))}) + "\n")
            time.sleep(POLITE_DELAY)
    record(path, f"{GOVUK}/search.json?filter_format=medical_safety_alert")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--months", type=int, default=12)
    args = ap.parse_args()
    fetch_fda()
    fetch_mhra()
    fetch_nhs(args.months)
    print("Done")


if __name__ == "__main__":
    main()
