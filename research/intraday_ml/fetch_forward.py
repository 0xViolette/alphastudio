"""Pinned public holdout inputs. No broker services or credentials."""

import hashlib
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime
from pathlib import Path

from research.opening_range import contracts
from research.opening_range.fetch import MARKET, download

ROOT = MARKET / "nse/equity-ml"
TAPE = ROOT / "1m"
FO = ROOT / "fo"
REPO = "olo-founder/olo-ai-training-data-nse-min-candle"
PIN = "0570761182b96724da3c43fdef547c139a3e93e8"


def get(record):
    directory, repo, rev, row = record
    out = directory / Path(row["path"]).name
    url = f"https://raw.githubusercontent.com/{repo}/{rev}/{row['path']}"
    data = out.read_bytes() if out.exists() else download(url)
    if hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() != row["sha"]:
        raise ValueError(out)
    if not out.exists():
        temp = out.with_suffix(".part")
        temp.write_bytes(data)
        temp.replace(out)


def files():
    path = TAPE / "tree.json"
    if not path.exists():
        path.write_bytes(download(f"https://api.github.com/repos/{REPO}/git/trees/{PIN}?recursive=1"))
    tree = json.loads(path.read_bytes())
    if tree["sha"] != PIN:
        raise ValueError("Unexpected revision")
    found = {}
    for row in tree["tree"]:
        name = row["path"]
        if name.startswith("Minute/NSE/") and name.endswith(".zip"):
            day = datetime.strptime(Path(name).stem, "%d%m%Y").date()
            if date(2025, 12, 1) <= day <= date(2026, 9, 24):
                found[day] = row
    return found


def main():
    TAPE.mkdir(parents=True, exist_ok=True)
    FO.mkdir(parents=True, exist_ok=True)
    budget_day = ROOT / "february.csv"
    if not budget_day.exists():
        url = "https://archives.nseindia.com/products/content/sec_bhavdata_full_01022026.csv"
        subprocess.run(["curl", "-L", "--http1.1", "-fsS", "--max-time", "60", url, "-o", str(budget_day)], check=True)
    if (
        hashlib.sha256(budget_day.read_bytes()).hexdigest()
        != "18aef3b3e75af4eb4d9b199b2fb1af692f4ac1798ceebc5f8a0a9c3cc0102247"
    ):
        raise ValueError("Recheck the 1 February NSE file")
    monthly = {}
    for row in json.loads((contracts.DIRECTORY / "tree.json").read_bytes())["tree"]:
        name = row["path"]
        if name.startswith("data/") and name.endswith(".csv.zip") and "2025/12" <= name[5:12] <= "2026/08":
            monthly[name[5:12]] = row
    assert len(monthly) == 9
    jobs = [(FO, contracts.REPO, contracts.REV, r) for r in monthly.values()]
    jobs.extend((TAPE, REPO, PIN, row) for day, row in sorted(files().items()))
    print(len(jobs), flush=True)
    with ThreadPoolExecutor(6) as pool:
        for n, _ in enumerate(pool.map(get, jobs)):
            if n % 30 == 0:
                print(n, flush=True)


if __name__ == "__main__":
    main()
