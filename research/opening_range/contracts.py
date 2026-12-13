"""Use a prior-month F&O bhavcopy for the historical short eligibility screen."""

import csv
import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from research.opening_range.fetch import MARKET, download

DIRECTORY = MARKET / "nse" / "stock-futures" / "1mo"
REPO = "SantoshSrinivas79/NSE-FNO-Data-bank"
REV = "0e793a9aa7c0c6e0925cebfa90305ec9729ad11d"


def fetch(row):
    dest = DIRECTORY / Path(row["path"]).name
    if not dest.exists():
        payload = download(f"https://raw.githubusercontent.com/{REPO}/{REV}/{row['path']}")
        if len(payload) != row["size"]:
            raise ValueError(dest)
        dest.write_bytes(payload)


def expiry(value):
    for fmt in ["%Y-%m-%d", "%d-%b-%Y", "%d-%m-%Y"]:
        try:
            return datetime.strptime(value.strip(), fmt).date()
        except ValueError:
            pass
    raise ValueError(value)


def symbols(directory=DIRECTORY):
    active = []
    for path in sorted(directory.glob("*.zip")):
        with zipfile.ZipFile(path) as z, z.open(z.namelist()[0]) as file:
            end = {}
            source = io.TextIOWrapper(file, encoding="utf-8-sig")
            header = next(csv.reader([next(source)]))
            futures = (line for line in source if "FUTSTK" in line or ",STF," in line)
            for row in csv.DictReader(futures, fieldnames=header):
                if row.get("INSTRUMENT", row.get("FinInstrmTp")) not in ("FUTSTK", "STF"):
                    continue
                sym = row.get("SYMBOL", row.get("TckrSymb"))
                until = expiry(row.get("EXPIRY_DT", row.get("XpryDt")))
                stamp = expiry(row.get("TIMESTAMP", row.get("TradDt")))
                end[sym] = max(end.get(sym, until), until)
            if not end:
                raise ValueError(path)
            active.extend((stamp, sym, last) for sym, last in end.items())
    return active


def main():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    p = DIRECTORY / "tree.json"
    if not p.exists():
        p.write_bytes(download(f"https://api.github.com/repos/{REPO}/git/trees/{REV}?recursive=1"))
    selected = {}
    for row in json.loads(p.read_bytes())["tree"]:
        name = row["path"]
        if name.startswith("data/") and name.endswith(".csv.zip") and "2020/04" <= name[5:12] <= "2025/11":
            selected[name[5:12]] = row
    (DIRECTORY / "source.json").write_text(
        json.dumps(
            {
                "source": f"https://github.com/{REPO}/tree/{REV}",
                "what": "One F&O bhavcopy per month, for use in the following month.",
            },
            indent=2,
        )
    )
    with ThreadPoolExecutor(3) as pool:
        list(pool.map(fetch, selected.values()))
    print(len(selected), len(symbols()))


if __name__ == "__main__":
    main()
