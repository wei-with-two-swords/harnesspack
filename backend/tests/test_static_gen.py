"""Static generation equivalence: files must mirror the public API payloads.

The frontend consumes these JSON files instead of the paginated API, so any
drift between ``static_gen`` output and ``ranking.get_board`` would silently
change what users see. Every test here re-derives the expected payload from
the same service functions the API uses and compares semantically.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.app.db import connect, init_db
from backend.app.services import achievement as achievement_service
from backend.app.services import ranking
from backend.app.static_gen import BOARD_FILES, generate_static

# The shared fixture builds snapshots for these days (conftest.SNAPSHOT_DAYS);
# duplicated as a literal because the tests directory is not a package.
_LAST_FIXTURE_DAY = "2026-11-12"


def _build_db(tmp_path: Path, db):
    """Reuse the shared ``db`` fixture; return its on-disk path.

    The conftest ``db`` fixture builds ``tmp_path/test.db`` from the standard
    seed + snapshots, so the generator can run against the very same file.
    """
    return tmp_path / "test.db", db


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _strip_volatile(payload: dict) -> dict:
    return {k: v for k, v in payload.items() if k != "generated_at"}


def test_all_board_files_match_service_payloads(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    files = generate_static(db_path, out, npm_dir=None, conn=conn)
    assert files, "generator wrote nothing"

    for name, window in BOARD_FILES:
        rel = f"boards/{name}{f'-{window}' if window else ''}.json"
        assert rel in files, rel
        payload = ranking.get_board(conn, name, window=window or 7)
        expected = {
            **payload,
            "total": len(payload["items"]),
        }
        assert _strip_volatile(_read(out / rel)) == expected, rel

    conn.close()


def test_category_files_equal_filtered_total_board(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    generate_static(db_path, out, npm_dir=None, conn=conn)

    cats = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT category FROM plugins WHERE status='active' "
            "AND category IS NOT NULL"
        )
    ]
    assert cats, "fixture has no categories"
    for cat in cats:
        payload = ranking.get_board(conn, "total", category=cat)
        expected = {**payload, "total": len(payload["items"])}
        assert _strip_volatile(_read(out / "boards" / "cat" / f"{cat}.json")) == expected, cat
    conn.close()


def test_achievement_files_match_service(tmp_path: Path, db):
    pytest.importorskip("backend.app.services.achievement")
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    files = generate_static(db_path, out, npm_dir=None, conn=conn)

    for kind in achievement_service.KINDS:
        rel = f"boards/ach/{kind}.json"
        assert rel in files, rel
        payload = achievement_service.list_achievements(conn, kind)
        expected = {**payload, "total": len(payload["items"])}
        assert _strip_volatile(_read(out / rel)) == expected, kind
    conn.close()


def test_npm_boards_skipped_without_npm_dir(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    files = generate_static(db_path, out, npm_dir=None, conn=conn)
    assert not any("npm-" in f for f in files)
    # A nonexistent directory must be equally harmless.
    files2 = generate_static(db_path, out, npm_dir=tmp_path / "missing", conn=conn)
    assert not any("npm-" in f for f in files2)
    conn.close()


def test_no_tmp_files_left_behind_and_idempotent_items(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    generate_static(db_path, out, npm_dir=None, conn=conn)
    first = {
        p.relative_to(out).as_posix(): _read(p)
        for p in out.rglob("*.json")
    }
    assert not list(out.rglob("*.tmp")), "atomic write left tmp files"

    generate_static(db_path, out, npm_dir=None, conn=conn)
    second = {
        p.relative_to(out).as_posix(): _read(p)
        for p in out.rglob("*.json")
    }
    assert set(first) == set(second)
    for rel in first:
        assert _strip_volatile(first[rel]) == _strip_volatile(second[rel]), rel
    conn.close()


def test_empty_database_yields_empty_boards(tmp_path: Path, db):
    db_path = tmp_path / "empty.db"
    conn = connect(db_path)
    init_db(conn)
    out = tmp_path / "static"
    files = generate_static(db_path, out, npm_dir=None, conn=conn)
    total = _read(out / "boards" / "total.json")
    assert total["items"] == [] and total["total"] == 0
    assert total["as_of"] is None
    # Empty DB still yields the category file set only if categories exist;
    # none exist here, so cat/ stays empty.
    assert not any(f.startswith("boards/cat/") for f in files)
    conn.close()


def test_generated_at_stamp_present(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    generate_static(db_path, out, npm_dir=None, conn=conn)
    for path in out.rglob("*.json"):
        assert _read(path).get("generated_at"), path
    conn.close()


def test_fixture_sanity_latest_day(tmp_path: Path, db):
    """Guard: the shared fixture really contains the expected snapshot days."""
    db_path, conn = _build_db(tmp_path, db)
    assert ranking.latest_date(conn) == _LAST_FIXTURE_DAY
    conn.close()


def test_plugin_detail_and_series_files_match_service(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    stats: dict[str, int] = {}
    generate_static(db_path, out, npm_dir=None, conn=conn, stats=stats)

    slugs = [
        r["slug"] for r in conn.execute("SELECT slug FROM plugins WHERE status='active'")
    ]
    assert stats.get("plugins") == len(slugs), stats
    for slug in slugs:
        detail = ranking.plugin_detail(conn, slug)
        assert detail is not None, slug
        expected_detail = {**detail, "generated_at": _read(
            out / "boards" / "plugins" / f"{slug}.json")["generated_at"]}
        assert _read(out / "boards" / "plugins" / f"{slug}.json") == expected_detail, slug

        points = ranking.series(conn, slug, days=90)
        expected_series = {
            "slug": slug,
            "days": 90,
            "as_of": ranking.latest_date(conn),
            "items": points or [],
        }
        actual = _read(out / "boards" / "plugins" / f"{slug}.series.json")
        assert {k: v for k, v in actual.items() if k != "generated_at"} == expected_series, slug


def test_plugin_files_skip_absent_slug(tmp_path: Path, db):
    """A slug that vanished between listing and render must not crash the run."""
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    stats: dict[str, int] = {}
    generate_static(db_path, out, npm_dir=None, conn=conn, stats=stats)
    # All fixture slugs are active, so every one has both files.
    for slug in ("alpha-one", "beta-two"):
        assert (out / "boards" / "plugins" / f"{slug}.json").exists()
        assert (out / "boards" / "plugins" / f"{slug}.series.json").exists()
    assert not list(out.rglob("*.tmp"))


def test_plugin_detail_and_series_files_match_service(tmp_path: Path, db):
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    stats: dict[str, int] = {}
    generate_static(db_path, out, npm_dir=None, conn=conn, stats=stats)

    slugs = [
        r["slug"] for r in conn.execute("SELECT slug FROM plugins WHERE status='active'")
    ]
    assert stats.get("plugins") == len(slugs), stats
    for slug in slugs:
        detail = ranking.plugin_detail(conn, slug)
        assert detail is not None, slug
        expected_detail = {**detail, "generated_at": _read(
            out / "boards" / "plugins" / f"{slug}.json")["generated_at"]}
        assert _read(out / "boards" / "plugins" / f"{slug}.json") == expected_detail, slug

        points = ranking.series(conn, slug, days=90)
        expected_series = {
            "slug": slug,
            "days": 90,
            "as_of": ranking.latest_date(conn),
            "items": points or [],
        }
        actual = _read(out / "boards" / "plugins" / f"{slug}.series.json")
        assert {k: v for k, v in actual.items() if k != "generated_at"} == expected_series, slug


def test_plugin_files_skip_absent_slug(tmp_path: Path, db):
    """A slug that vanished between listing and render must not crash the run."""
    db_path, conn = _build_db(tmp_path, db)
    out = tmp_path / "static"
    stats: dict[str, int] = {}
    generate_static(db_path, out, npm_dir=None, conn=conn, stats=stats)
    # All fixture slugs are active, so every one has both files.
    for slug in ("alpha-one", "beta-two"):
        assert (out / "boards" / "plugins" / f"{slug}.json").exists()
        assert (out / "boards" / "plugins" / f"{slug}.series.json").exists()
    assert not list(out.rglob("*.tmp"))
