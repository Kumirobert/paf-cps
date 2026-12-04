"""Load the synthetic benchmark (data/benchmark.csv) as feature matrices."""
from __future__ import annotations

import csv
from collections import defaultdict
from datetime import datetime
from functools import lru_cache

import numpy as np

from .config import settings
from .features import enrich


def parse_ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


@lru_cache(maxsize=1)
def load() -> dict[str, tuple[np.ndarray, np.ndarray]]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    with (settings.data_dir / "benchmark.csv").open() as f:
        for r in csv.DictReader(f):
            r["observed_at"] = parse_ts(r["observed_at"])
            groups[(r["split"], r["asset_name"])].append(r)
    out: dict[str, tuple[list, list]] = {"train": ([], []), "test": ([], [])}
    for (split, _), rows in groups.items():
        rated, cap = float(rows[0]["rated_power_kw"]), float(rows[0]["capacity_mwh"])
        for e in enrich(rows, rated, cap):
            if e["features"] is not None:
                out[split][0].append(e["features"])
                out[split][1].append(int(e["label"]))
    return {k: (np.array(X, dtype=float), np.array(y, dtype=int)) for k, (X, y) in out.items()}
