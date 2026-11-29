"""Build tests/fixtures/panasonic_pu3h_captured.json.gz from the captured wig.

The wig (hair_wigs/panasonic-captured.wig.json, 9.7 MB of Pronto codes) was
built from ESPHome captures of the S2403PU3H-1 remote. This reduces it to the
decoded frames of each code plus one code's raw durations, so the regression
test can replay every captured state without the wig.

Usage: python scripts/build_pu3h_fixture.py [path/to/wig.json]
"""

from __future__ import annotations

import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_WIG = ROOT / "hair_wigs" / "panasonic-captured.wig.json"
OUT = ROOT / "tests" / "fixtures" / "panasonic_pu3h_captured.json.gz"


def pronto_durations(pronto: str) -> list[int]:
    """Return the mark/space durations (µs) of a learned Pronto code."""
    words = [int(w, 16) for w in pronto.split()]
    if words[0] != 0:
        raise ValueError("not a learned (0000) Pronto code")
    period = words[1] * 0.241246
    return [round(w * period) for w in words[4:]]


def decode_frames(durations: list[int]) -> list[str]:
    """Split durations into frames and decode each as LSB-first hex bytes."""
    frames: list[list[int]] = []
    bits: list[int] | None = None
    for i in range(0, len(durations) - 1, 2):
        mark, space = durations[i], durations[i + 1]
        if mark > 2500:  # header
            bits = []
            continue
        if bits is None:
            raise ValueError("data before header")
        if space > 5000 or space == 0:  # frame gap or end of code
            frames.append(bits)
            bits = None
            continue
        bits.append(1 if space > 800 else 0)
    if bits:
        frames.append(bits)
    out = []
    for b in frames:
        if len(b) % 8:
            raise ValueError(f"frame of {len(b)} bits")
        out.append(
            bytes(
                sum(b[k * 8 + j] << j for j in range(8)) for k in range(len(b) // 8)
            ).hex()
        )
    return out


def main(wig_path: Path) -> None:
    climate = json.loads(wig_path.read_text())["climate"]
    cells = []
    groups = [(None, climate["cells"])] + [
        (extra["key"], extra["cells"]) for extra in climate.get("extras", [])
    ]
    for preset, group in groups:
        for cell in group:
            cells.append(
                [
                    cell["mode"],
                    cell["fan"],
                    cell["swing"],
                    cell.get("temp"),
                    preset,
                    decode_frames(pronto_durations(cell["pronto"])),
                ]
            )
    off = pronto_durations(climate["off"])
    fixture = {
        "source": wig_path.name,
        "model": "S2403PU3H-1",
        "cells": cells,
        "off": {"frames": decode_frames(off), "durations": off},
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.GzipFile(OUT, "wb", mtime=0) as fh:
        fh.write(json.dumps(fixture, separators=(",", ":")).encode())
    print(f"{len(cells)} cells -> {OUT} ({OUT.stat().st_size} bytes)")


if __name__ == "__main__":
    main(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_WIG)
