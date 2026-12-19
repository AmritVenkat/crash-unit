"""Adapter for the public PTW fall dataset:
Boubezoul A., Dufour F., Bouaziz S., Larnaudie B., Espie S. "Dataset on powered two wheelers fall and
critical events detection", Data in Brief 25 (2019) 103828, doi:10.1016/j.dib.2019.103828, CC BY 4.0.

Files (git-ignored) go in data/datasets/boubezoul/ - see data/SOURCES.md for download links.
Format (from the dataset ReadMe): tab-separated, 1 kHz, time (s), Ax Ay Az (m/s^2), Rx Ry Rz (deg/s).
Observed by us: gravity on +Z at rest, |a| never above 2.6 g, gyro flat-tops near 110 deg/s (likely sensor
range), some files have truncated rows (skipped) and all-zero rows at start/end (trimmed). No GPS speed, no fall-time labels: ground truth is the
run label only (fall run vs extreme-manoeuvre run).
"""
from __future__ import annotations

import pathlib

import numpy as np

from crashsense.detector import Sample

ROOT = pathlib.Path(__file__).resolve().parents[2] / "data" / "datasets" / "boubezoul"
G = 9.80665
DECIM = 5  # 1 kHz -> 200 Hz by 5-sample block average


def load_raw(path) -> np.ndarray:
    rows = []
    with open(path, encoding="latin1") as fh:
        next(fh)
        for line in fh:
            p = line.strip().split("\t")
            if len(p) < 7:
                continue
            try:
                rows.append([float(x) for x in p[:7]])
            except ValueError:
                continue
    d = np.array(rows)
    nz = np.where(np.abs(d[:, 1:4]).sum(1) > 0)[0]  # all-zero rows before logging starts / after it stops
    return d[nz[0]:nz[-1] + 1]


def to_samples(d: np.ndarray) -> list:
    n = len(d) // DECIM
    b = d[: n * DECIM].reshape(n, DECIM, 7).mean(axis=1)
    t0 = b[0, 0]
    out = []
    for r in b:
        a = r[1:4] / G
        out.append(Sample(t=float(r[0] - t0), ax=a[0], ay=a[1], az=a[2], gx=r[4], gy=r[5], gz=r[6],
                          hax=a[0], hay=a[1], haz=a[2],  # no high-g channel in this dataset
                          speed_kmh=None, lat=None, lon=None, fix_age_s=0.0, ext_power=True))
    return out


def runs():
    """Yields (name, is_fall, samples). Empty if the files are not downloaded."""
    for f in sorted(ROOT.glob("*/*/*.csv")):
        yield f.stem, f.parent.parent.name.startswith("Falls"), to_samples(load_raw(f))
