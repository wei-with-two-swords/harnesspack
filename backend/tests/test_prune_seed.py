"""Regression: prune_seed must parse only the tail of the snapshot directory.

The capture chain runs ``prune_seed.py`` inside a 460MB MemoryMax cgroup. The
old ``load_recent_snapshots`` parsed *every* snapshot JSON before slicing the
last ``window`` entries; with 27 accumulated snapshots (~160MB on disk, ~1.5GB
as dicts) every run died in the OOM killer (2026-12-16). Sorting paths first
and parsing only the tail keeps memory O(window).
"""

from __future__ import annotations

import json
from pathlib import Path

from scripts.prune_seed import load_recent_snapshots


def _write_snapshot(directory: Path, day: str, slugs: list[tuple[str, str]]) -> None:
    payload = {"date": day, "plugins": [{"slug": s, "status": st} for s, st in slugs]}
    (directory / f"{day}.json").write_text(json.dumps(payload), encoding="utf-8")


def _payload_slugs(entries: list[tuple[str, dict]]) -> list[str]:
    return [day for day, _ in entries]


def test_loads_only_recent_window(tmp_path: Path) -> None:
    # Written deliberately out of order on disk: glob order must not matter.
    for day in ("2026-12-04", "2026-12-02", "2026-12-07", "2026-12-03",
                "2026-12-06", "2026-12-05", "2026-12-08"):
        _write_snapshot(tmp_path, day, [("alpha", "ok")])

    entries = load_recent_snapshots(tmp_path, 5)

    assert _payload_slugs(entries) == [
        "2026-12-04", "2026-12-05", "2026-12-06", "2026-12-07", "2026-12-08",
    ]


def test_ignores_non_snapshot_and_corrupt_files(tmp_path: Path) -> None:
    _write_snapshot(tmp_path, "2026-12-01", [("alpha", "ok")])
    _write_snapshot(tmp_path, "2026-12-02", [("alpha", "ok")])
    (tmp_path / "not-a-date.json").write_text("{}", encoding="utf-8")
    (tmp_path / "2026-12-03.json").write_text("{corrupt", encoding="utf-8")

    entries = load_recent_snapshots(tmp_path, 5)

    assert _payload_slugs(entries) == ["2026-12-01", "2026-12-02"]


def test_window_larger_than_directory(tmp_path: Path) -> None:
    _write_snapshot(tmp_path, "2026-12-01", [("alpha", "not_found")])

    entries = load_recent_snapshots(tmp_path, 5)

    assert _payload_slugs(entries) == ["2026-12-01"]
    assert entries[0][1]["plugins"][0]["slug"] == "alpha"
