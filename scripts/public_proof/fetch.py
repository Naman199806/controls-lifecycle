"""Download the two public datasets for the proof run (brief 160) into ``.public-data/`` and check their SHA-256.

    python -m scripts.public_proof.fetch            # download what is missing, verify everything
    python -m scripts.public_proof.fetch --verify   # verify only, no network

The files are CC BY 4.0 and are never committed (``.public-data/`` is gitignored). A file whose SHA-256 differs from
the value pinned here is rejected: the published numbers belong to exactly these bytes.
Read-only toward plant systems: this only reads two public Zenodo records.
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / ".public-data"


@dataclass(frozen=True)
class Dataset:
    key: str
    title: str
    authors: tuple[str, ...]
    record: str          # the Zenodo record (version) we used
    version: str
    published: str
    doi: str
    licence: str
    files: dict[str, str]  # file name -> SHA-256

    @property
    def url(self) -> str:
        return f"https://doi.org/{self.doi}"

    def file_url(self, name: str) -> str:
        return f"https://zenodo.org/api/records/{self.record}/files/{name}/content"

    def folder(self, base: Path = DATA_DIR) -> Path:
        return base / self.key


HEAVY_CLAY = Dataset(
    key="heavy_clay",
    title="Overall Equipment Effectiveness and Downtime datasets in Heavy Clay production line",
    authors=("Panos Ntoas", "Andreas Kyprianou"),          # the README; the Zenodo record lists the first author
    record="24553268", version="v2", published="2026-11-26",
    doi="10.5281/zenodo.24553268", licence="CC BY 4.0",
    files={
        "DowntimeDataset.csv": "4664bc533007cf3058759da9540b80280f681a4c71f75c703b8e7385c208950e",
        "DowntimeDataset_afterLSS.csv": "0a0c152992118d31a68fb5e927a44ef98a7736b6bd6a871d0d5eeb16909fba07",
        "OEEdataset.csv": "63345e0ff79730e94b38b1b22dbc635c37680079de73632a10ec7dccd9c9dbcd",
        "OEEdataset_afterLSS.csv": "33a0c4703c8defe596bee5a45026ceed4225407192f32ec9bd08ede6e1c75568",
        "README.md": "424e5baad2fb10f1e7f58629e0fea8a0a0bf6658e242c3ebf6f038dc866404ad",
    },
)

PIADE = Dataset(
    key="piade",
    title="Packaging Industry Anomaly DEtection (PIADE) Dataset",
    authors=("Diego Tosato", "Enrico Convento", "Chiara Masiero", "Gian Antonio Susto", "Alessandro Beghi"),
    record="7071747", version="1.0.0", published="2022-09-29",
    doi="10.5281/zenodo.7071747", licence="CC BY 4.0",
    files={"raw_data.csv": "b52561a399d714aa3b084520d6bf86d66c1d2f010fc8cbe1d85b2332806fcb72"},
)

DATASETS = (HEAVY_CLAY, PIADE)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class ChecksumMismatch(RuntimeError):
    pass


def verify(ds: Dataset, base: Path = DATA_DIR) -> dict[str, str]:
    """SHA-256 of every file of ``ds``; raises when a file is missing or differs from the pinned value."""
    out = {}
    for name, want in ds.files.items():
        p = ds.folder(base) / name
        if not p.exists():
            raise FileNotFoundError(f"{p} is missing: run python -m scripts.public_proof.fetch")
        got = sha256(p)
        if got != want:
            raise ChecksumMismatch(f"{ds.key}/{name}: SHA-256 {got} is not the pinned {want}")
        out[name] = got
    return out


def download(ds: Dataset, base: Path = DATA_DIR) -> None:
    folder = ds.folder(base)
    folder.mkdir(parents=True, exist_ok=True)
    for name in ds.files:
        p = folder / name
        if p.exists():
            continue
        tmp = p.with_suffix(p.suffix + ".part")
        req = urllib.request.Request(ds.file_url(name), headers={"User-Agent": "public-proof-fetch"})
        with urllib.request.urlopen(req, timeout=120) as r, tmp.open("wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)
        tmp.replace(p)
        print(f"downloaded {ds.key}/{name}", flush=True)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--verify", action="store_true", help="check the pinned SHA-256 only, no download")
    ap.add_argument("--dir", type=Path, default=DATA_DIR)
    a = ap.parse_args(argv)
    ok = True
    for ds in DATASETS:
        if not a.verify:
            download(ds, a.dir)
        try:
            for name, h in verify(ds, a.dir).items():
                print(f"ok  {ds.key}/{name}  {h}")
        except (ChecksumMismatch, FileNotFoundError) as e:
            print(f"FAIL {e}", file=sys.stderr)
            ok = False
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
