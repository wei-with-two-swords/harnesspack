"""Static board generation: pre-render every daily board as a JSON file.

The public boards are pure functions of (database, day, window, category,
range). Computing them per request was the single largest memory hotspot on
the 1G server (2026-11-27/30 outage chain). This module renders each board
*once* per data refresh into plain JSON files that nginx serves directly;
FastAPI only keeps the truly dynamic endpoints (community, auth, search).

Design invariants:

- The payload of each file is semantically identical to what
  ``GET /api/v1/rankings/<board>`` would return for ``limit=200, offset=0``
  repeated to the end -- i.e. the *full* ``items`` list plus ``total``.
  The frontend slices pages client-side.
- Writes are atomic (tmp file + ``os.replace``): nginx never observes a
  half-written file, and a failed run leaves the previous generation in
  place, so generation failures degrade to "slightly stale data" instead
  of an outage.
- All board math is delegated to :mod:`backend.app.services.ranking`, so
  the equivalence tests written for the API path cover this module too.

Run from cron/systemd after ingest::

    python -m backend.app.static_gen
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import get_settings
from .services import ranking

# Achievements are part of an in-progress feature; the module may be absent
# on deployments that predate it. Skip those files gracefully instead of
# failing the whole daily generation.
try:
    from .services import achievement as achievement_service
except ImportError:  # pragma: no cover - depends on deployment vintage
    achievement_service = None  # type: ignore[assignment]

# (board_name, window) pairs rendered without a category filter. ``None``
# window means the board ignores the parameter (total/velocity/rookie).
BOARD_FILES: tuple[tuple[str, int | None], ...] = (
    ("total", None),
    ("velocity", None),
    ("rookie", None),
    ("growth", 7),
    ("growth", 30),
    ("darkhorse", 7),
    ("quality", 7),
    ("quality", 30),
)

NPM_RANGES: tuple[str, ...] = ranking.NPM_RANGES
ACHIEVEMENT_KINDS: tuple[str, ...] = (
    achievement_service.KINDS if achievement_service is not None else ()
)

# Detail-page star curves are rendered for 30/90 day windows (the only two
# the UI offers). One 90-day file per plugin covers both: the frontend keeps
# the last N points client-side.
SERIES_DAYS = 90

_SAFE_NAME = re.compile(r"[^a-zA-Z0-9_-]+")


def _safe_component(name: str) -> str:
    """Filesystem-safe slug for category names (mirrors og_cache rules)."""
    cleaned = _SAFE_NAME.sub("-", name).strip("-")
    return cleaned or "other"


def _dump(path: Path, payload: dict[str, Any]) -> None:
    """Atomically write ``payload`` as compact UTF-8 JSON plus a .gz sibling.

    The full board files reach ~6 MB raw; nginx's ``gzip_static`` serves the
    sibling directly on cache misses, so the worker never spends CPU (or
    transient memory) compressing 12k-row payloads per request.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(body, encoding="utf-8")
    os.replace(tmp, path)
    gz_path = Path(str(path) + ".gz")
    gz_tmp = Path(str(gz_path) + ".tmp")
    gz_tmp.write_bytes(gzip.compress(body.encode("utf-8"), compresslevel=6, mtime=0))
    os.replace(gz_tmp, gz_path)


def _generated_at() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def generate_plugins(
    conn: sqlite3.Connection,
    out_dir: str | Path,
    series_days: int = SERIES_DAYS,
) -> int:
    """Render per-plugin detail + series JSON; return the plugin count.

    ~12k plugins x 2 files. Each file mirrors the corresponding API payload
    exactly (``/api/v1/plugins/{slug}`` and ``.../series?days=90``), so the
    detail page can switch to static with a plain 404-fallback to the API.
    Progress is not logged per file -- 24k emits would flood the journal.
    """
    out_root = Path(out_dir) / "boards" / "plugins"
    stamp = _generated_at()
    as_of = ranking.latest_date(conn)
    slugs = [
        r["slug"]
        for r in conn.execute("SELECT slug FROM plugins WHERE status='active'")
    ]
    count = 0
    for slug in slugs:
        detail = ranking.plugin_detail(conn, slug)
        if detail is None:
            continue
        _dump(out_root / f"{slug}.json", {**detail, "generated_at": stamp})
        points = ranking.series(conn, slug, days=series_days)
        _dump(
            out_root / f"{slug}.series.json",
            {
                "slug": slug,
                "days": series_days,
                "as_of": as_of,
                "items": points or [],
                "generated_at": stamp,
            },
        )
        count += 1
    return count


def generate_static(
    db_path: str | Path,
    out_dir: str | Path,
    npm_dir: str | Path | None = None,
    conn: sqlite3.Connection | None = None,
    stats: dict[str, int] | None = None,
) -> list[str]:
    """Render every board variant under ``out_dir``; return written paths.

    Args:
        db_path: Path to the SQLite database.
        out_dir: Output directory (files land in ``boards/`` beneath it).
        npm_dir: npm download snapshots directory; npm boards are skipped
            when ``None`` or missing so a fresh deploy without npm data
            still produces all GitHub boards.
        conn: Reuse an existing connection (tests); otherwise a short-lived
            read-only connection is opened per call group.
        stats: Optional dict filled with counts (``plugins`` = number of
            detail+series file pairs) for the CLI summary.

    Returns:
        Sorted list of board files written, relative to ``out_dir``. Plugin
        files are intentionally NOT listed -- 24k paths would flood logs.
    """
    out_root = Path(out_dir) / "boards"
    written: list[str] = []
    stamp = _generated_at()
    own_conn = conn is None
    if own_conn:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        # ranking's helpers index rows by column name.
        conn.row_factory = sqlite3.Row

    assert conn is not None
    try:
        def emit(rel_path: str, payload: dict[str, Any]) -> None:
            body = {**payload, "total": len(payload.get("items") or []), "generated_at": stamp}
            _dump(out_root / rel_path, body)
            written.append(f"boards/{rel_path}")

        # GitHub star boards (full item list; no pagination slicing).
        for name, window in BOARD_FILES:
            payload = ranking.get_board(conn, name, window=window or 7)
            emit(f"{name}{f'-{window}' if window else ''}.json", payload)

        # Category view: the total board filtered per category.
        cat_rows = conn.execute(
            "SELECT DISTINCT category FROM plugins WHERE status='active' "
            "AND category IS NOT NULL ORDER BY category"
        ).fetchall()
        for (cat,) in cat_rows:
            payload = ranking.get_board(conn, "total", category=cat)
            emit(f"cat/{_safe_component(cat)}.json", payload)

        # npm boards need the download snapshots; optional by design.
        if npm_dir is not None and Path(npm_dir).is_dir():
            for rng in NPM_RANGES:
                payload = ranking.get_board(
                    conn, ranking.NPM_BOARD, npm_dir=npm_dir, range=rng
                )
                emit(f"npm-{rng}.json", payload)

        # Achievement champions (settled periods only, so daily is fine).
        for kind in ACHIEVEMENT_KINDS:
            payload = achievement_service.list_achievements(conn, kind)
            emit(f"ach/{kind}.json", payload)

        # Per-plugin detail + series files (the bulk: ~12k x 2). Written
        # after the boards so a partly-finished plugin sweep never blocks
        # board serving; each file is atomic on its own.
        n = generate_plugins(conn, out_dir, series_days=SERIES_DAYS)
        if stats is not None:
            stats["plugins"] = n
    finally:
        if own_conn:
            conn.close()

    return sorted(written)


def generate_achievements_static(
    db_path: str | Path,
    out_dir: str | Path,
    conn: sqlite3.Connection | None = None,
) -> list[str]:
    """Re-render only the ``ach/<kind>.json`` champion files.

    Lightweight companion to :func:`generate_static` for the settlement
    path: a monthly/yearly settlement must be visible on the frontend
    immediately, but the full sweep (detail+series for every plugin)
    takes hours and only runs in the morning chain.

    Args:
        db_path: Path to the SQLite database (ignored when ``conn`` given).
        out_dir: Output directory (files land in ``boards/ach/`` beneath it).
        conn: Reuse an existing connection (tests); otherwise a short-lived
            read-only connection is opened.

    Returns:
        Sorted list of written paths, relative to ``out_dir``.
    """
    if achievement_service is None:
        return []
    out_root = Path(out_dir) / "boards"
    stamp = _generated_at()
    written: list[str] = []
    own_conn = conn is None
    if own_conn:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        conn.row_factory = sqlite3.Row
    assert conn is not None
    try:
        for kind in ACHIEVEMENT_KINDS:
            payload = achievement_service.list_achievements(conn, kind)
            body = {**payload, "total": len(payload.get("items") or []), "generated_at": stamp}
            _dump(out_root / "ach" / f"{kind}.json", body)
            written.append(f"boards/ach/{kind}.json")
    finally:
        if own_conn:
            conn.close()
    return sorted(written)


def main(argv: list[str] | None = None) -> int:
    """CLI entry: ``python -m backend.app.static_gen [--db X] [--out Y]``."""
    parser = argparse.ArgumentParser(description="Render static board JSON files")
    settings = get_settings()
    parser.add_argument("--db", default=str(settings.db_path))
    parser.add_argument("--out", default=str(settings.static_dir))
    parser.add_argument("--npm-dir", default=str(settings.npm_downloads_dir))
    args = parser.parse_args(argv)

    npm_dir = Path(args.npm_dir) if Path(args.npm_dir).is_dir() else None
    stats: dict[str, int] = {}
    files = generate_static(args.db, args.out, npm_dir=npm_dir, stats=stats)
    print(f"static gen: wrote {len(files)} board files under {args.out}")
    for rel in files:
        print(f"  {rel}")
    if "plugins" in stats:
        print(f"static gen: wrote {stats['plugins']} plugin detail+series pairs")
    return 0


if __name__ == "__main__":
    sys.exit(main())
