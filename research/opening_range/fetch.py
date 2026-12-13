"""Pin the public minute archive. Validate each file against the published Git object ID."""

import hashlib
import json
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote

from workspace import MARKET

DIRECTORY = MARKET / "nse" / "equity-backfill" / "1m"
REPO = "rahulkanadia/IndianMarkets_DataBackfill"
REV = "af4d583e9bc0b5d7567b33bd5ec575cee5cbae3a"


def download(url):
    # A new stdout stream per attempt prevents a partial first response being prepended to a retry.
    for n in range(3):
        try:
            return subprocess.check_output(["curl", "-fsSL", "--max-time", "90", url])
        except subprocess.CalledProcessError:
            if n == 2:
                raise


def get(row):
    name = row["path"]
    if not re.fullmatch(r"[A-Za-z0-9&_.-]+\.parquet", name) or "INDEX" in name:
        return
    dest = DIRECTORY / name
    try:
        payload = (
            dest.read_bytes()
            if dest.exists()
            else download(f"https://raw.githubusercontent.com/{REPO}/{REV}/{quote(name)}")
        )
        if hashlib.sha1(f"blob {len(payload)}\0".encode() + payload).hexdigest() != row["sha"]:
            raise ValueError("bad file")
        if not dest.exists():
            dest.write_bytes(payload)
    except (ValueError, subprocess.CalledProcessError) as error:
        print(name, error, flush=True)


def main():
    DIRECTORY.mkdir(parents=True, exist_ok=True)
    path = DIRECTORY / "tree.json"
    if not path.exists():
        path.write_bytes(download(f"https://api.github.com/repos/{REPO}/git/trees/{REV}?recursive=1"))
    tree = json.loads(path.read_bytes())
    if tree["sha"] != REV:
        raise ValueError("wrong revision")
    (DIRECTORY / "source.json").write_text(
        json.dumps(
            {
                "source": f"https://github.com/{REPO}/tree/{REV}",
                "what": "Equity one minute OHLCV as distributed. Treat dates as IST minute starts. Survivor sample.",
            },
            indent=2,
        )
    )
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(get, tree["tree"]))
    missing = [
        r["path"]
        for r in tree["tree"]
        if r["path"].endswith(".parquet") and "INDEX" not in r["path"] and not (DIRECTORY / r["path"]).exists()
    ]
    if missing:
        raise RuntimeError(f"Missing stock files {missing}")
    print(len(list(DIRECTORY.glob("*.parquet"))), "files")


if __name__ == "__main__":
    main()
