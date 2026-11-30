from __future__ import annotations

import json
import sqlite3
from datetime import date

from backend.app.services import achievement


def _ids(conn: sqlite3.Connection) -> dict[str, int]:
    return {
        row["slug"]: row["id"]
        for row in conn.execute("SELECT id, slug FROM plugins").fetchall()
    }


def _set_star(conn: sqlite3.Connection, slug: str, day: str, count: int) -> None:
    plugin_id = _ids(conn)[slug]
    conn.execute(
        "INSERT OR REPLACE INTO stars (plugin_id, date, count, delta, is_anomaly) "
        "VALUES (?, ?, ?, NULL, 0)",
        (plugin_id, day, count),
    )
    conn.commit()


def test_star_month_champion_uses_period_boundaries(db):
    _set_star(db, "alpha-one", "2026-10-31", 100)
    _set_star(db, "beta-two", "2026-10-31", 50)
    _set_star(db, "alpha-one", "2026-11-30", 180)
    _set_star(db, "beta-two", "2026-11-30", 200)

    result = achievement.settle(
        db, today=date(2026, 12, 1), kinds=("star_month",), force=True
    )
    assert result["results"][0]["status"] == "settled"

    payload = achievement.list_achievements(db, "star_month")
    assert payload["items"][0]["period"] == "2026-11"
    assert payload["items"][0]["slug"] == "beta-two"
    assert payload["items"][0]["metric"] == 150
    assert payload["items"][0]["data_start"] == "2026-11-01"
    assert payload["items"][0]["data_end"] == "2026-11-30"
    assert payload["items"][0]["badge"] == "champion"


def test_star_year_requires_base_snapshot(db):
    _set_star(db, "alpha-one", "2026-12-31", 500)
    result = achievement.settle(
        db, today=date(2027, 1, 1), kinds=("star_year",), force=True
    )
    assert result["results"][0]["status"] == "skipped"
    assert achievement.list_achievements(db, "star_year")["items"] == []

    _set_star(db, "alpha-one", "2025-12-31", 100)
    achievement.settle(db, today=date(2027, 1, 1), kinds=("star_year",), force=True)
    items = achievement.list_achievements(db, "star_year")["items"]
    assert items[0]["period"] == "2026"
    assert items[0]["metric"] == 400


def test_download_champion_sums_natural_month(tmp_path, db):
    npm_dir = tmp_path / "npm"
    npm_dir.mkdir()
    (npm_dir / "archive.json").write_text(
        json.dumps({
            "alpha-pkg": {"2026-10-31": 9999, "2026-11-01": 100, "2026-11-02": 50},
            "beta-pkg": {"2026-11-01": 120, "2026-11-15": 80, "2026-12-01": 9999},
        }),
        encoding="utf-8",
    )
    db.execute(
        "UPDATE plugins SET npm_package = CASE slug "
        "WHEN 'alpha-one' THEN 'alpha-pkg' WHEN 'beta-two' THEN 'beta-pkg' ELSE npm_package END"
    )
    db.commit()

    result = achievement.settle(
        db, npm_dir=npm_dir, today=date(2026, 12, 1),
        kinds=("download_month",), force=True,
    )
    assert result["results"][0]["status"] == "settled"
    items = achievement.list_achievements(db, "download_month")["items"]
    assert items[0]["slug"] == "beta-two"
    assert items[0]["metric"] == 200
    assert items[0]["observed_days"] == 2
    assert items[0]["npm_package"] == "beta-pkg"


def test_settlement_is_idempotent_unless_forced(db):
    _set_star(db, "alpha-one", "2026-10-31", 100)
    _set_star(db, "alpha-one", "2026-11-30", 300)

    first = achievement.settle(db, today=date(2026, 12, 1), kinds=("star_month",))
    second = achievement.settle(db, today=date(2026, 12, 1), kinds=("star_month",))
    assert first["results"][0]["status"] == "settled"
    assert second["results"][0]["status"] == "already"
    assert len(achievement.list_achievements(db, "star_month")["items"]) == 1

    _set_star(db, "alpha-one", "2026-11-30", 400)
    forced = achievement.settle(
        db, today=date(2026, 12, 1), kinds=("star_month",), force=True
    )
    assert forced["results"][0]["status"] == "settled"
    assert achievement.list_achievements(db, "star_month")["items"][0]["metric"] == 300


def test_achievements_api_filters_and_rejects_unknown_kind(client):
    conn = sqlite3.connect(client.app.state.settings.db_path)
    conn.row_factory = sqlite3.Row
    conn.execute(
        "INSERT INTO achievements (kind, period, slug, name, owner, repo, metric, computed_at) "
        "VALUES ('star_month', '2026-11', 'alpha-one', 'Alpha One', 'alpha', 'one', 120, '2026-12-01T00:00:00Z')"
    )
    conn.commit()
    conn.close()

    response = client.get("/api/v1/achievements", params={"kind": "star_month"})
    assert response.status_code == 200
    assert response.json()["total"] == 1
    assert response.json()["items"][0]["period"] == "2026-11"

    bad = client.get("/api/v1/achievements", params={"kind": "weekly"})
    assert bad.status_code == 400
