"""Period champion settlement and reads for the achievements board.

Champions are settled once per completed calendar period and stored in
``achievements``. Writing a row is idempotent: a repeated timer firing either
does nothing (default) or overwrites the same period (``force=True``).

STAR growth is the difference between the last snapshot before the period and
the last snapshot inside it. Never sum ``stars.delta`` here: that column is the
change since the previous observation, which is not the same as a calendar
period when snapshots are missing. npm growth is the sum of
``npm_downloads/archive.json`` over the calendar period, not the rolling
windows in ``latest.json``.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date as Date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

KINDS = ("star_month", "star_year", "download_month", "download_year")
STAR_KINDS = ("star_month", "star_year")
DOWNLOAD_KINDS = ("download_month", "download_year")
METRIC_LABELS = {
    "star_month": "月度涨星",
    "star_year": "年度涨星",
    "download_month": "月度下载",
    "download_year": "年度下载",
}


class AchievementError(ValueError):
    pass


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _periods(today: Date) -> dict[str, tuple[str, str, str]]:
    """Return ``kind -> (period, start, end)`` for the last complete periods."""
    first_of_month = today.replace(day=1)
    month_end = first_of_month - timedelta(days=1)
    month_start = month_end.replace(day=1)
    year = today.year - 1
    return {
        "star_month": (month_start.strftime("%Y-%m"), month_start.isoformat(), month_end.isoformat()),
        "star_year": (str(year), f"{year}-01-01", f"{year}-12-31"),
        "download_month": (month_start.strftime("%Y-%m"), month_start.isoformat(), month_end.isoformat()),
        "download_year": (str(year), f"{year}-01-01", f"{year}-12-31"),
    }


def _load_json(path: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return payload if isinstance(payload, dict) else None


def _row_payload(
    row: dict[str, Any],
    kind: str,
    period: str,
    metric: int,
    start: str,
    end: str,
    observed_days: int,
) -> dict[str, Any]:
    return {
        "kind": kind,
        "period": period,
        "slug": row["slug"],
        "name": row["name"],
        "owner": row["owner"],
        "repo": row["repo"],
        "description": row.get("description"),
        "category": row.get("category"),
        "harness": row.get("harness"),
        "url": row.get("url"),
        "npm_package": row.get("npm_package"),
        "metric": int(metric),
        "stars": row.get("stars"),
        "data_start": start,
        "data_end": end,
        "observed_days": int(observed_days),
        "computed_at": _now_iso(),
    }


def _settle_star(
    conn: sqlite3.Connection,
    kind: str,
    period: str,
    start: str,
    end: str,
    force: bool,
) -> dict[str, Any]:
    base_day = conn.execute(
        "SELECT MAX(date) FROM stars WHERE date < ?", (start,)
    ).fetchone()[0]
    end_day = conn.execute(
        "SELECT MAX(date) FROM stars WHERE date <= ?", (end,)
    ).fetchone()[0]
    if not base_day or not end_day or end_day < start:
        return {
            "kind": kind,
            "period": period,
            "status": "skipped",
            "reason": "周期首尾缺少快照，不授予冠军。",
        }

    observed_days = conn.execute(
        "SELECT COUNT(DISTINCT date) FROM stars WHERE date BETWEEN ? AND ?", (start, end)
    ).fetchone()[0]
    rows = conn.execute(
        """
        SELECT p.slug, p.name, p.owner, p.repo, p.description, p.category,
               p.harness, p.url, p.npm_package, s_end.count AS stars,
               s_end.count - s_base.count AS metric
        FROM stars s_end
        JOIN stars s_base ON s_base.plugin_id = s_end.plugin_id AND s_base.date = ?
        JOIN plugins p ON p.id = s_end.plugin_id AND p.status = 'active'
        WHERE s_end.date = ?
        """,
        (base_day, end_day),
    ).fetchall()
    candidates = [dict(row) for row in rows if (row["metric"] or 0) > 0]
    if not candidates:
        return {
            "kind": kind,
            "period": period,
            "status": "skipped",
            "reason": "没有正增长的插件。",
        }
    winner = min(
        candidates,
        key=lambda row: (
            -int(row["metric"]),
            -(row["stars"] or 0),
            (row["name"] or "").lower(),
            row["slug"],
        ),
    )
    payload = _row_payload(winner, kind, period, int(winner["metric"]), start, end, observed_days)
    status = _upsert(conn, payload, force)
    return {
        "kind": kind,
        "period": period,
        "status": status,
        "slug": payload["slug"],
        "metric": payload["metric"],
        "base_day": base_day,
        "end_day": end_day,
    }


def _settle_download(
    conn: sqlite3.Connection,
    npm_dir: str | Path | None,
    kind: str,
    period: str,
    start: str,
    end: str,
    force: bool,
) -> dict[str, Any]:
    archive = _load_json(Path(npm_dir) / "archive.json") if npm_dir else None
    if archive is None:
        return {
            "kind": kind,
            "period": period,
            "status": "skipped",
            "reason": "npm 下载归档不可用。",
        }

    by_package: dict[str, dict[str, Any]] = {}
    rows = conn.execute(
        """
        SELECT slug, name, owner, repo, description, category, harness, url,
               npm_package, stars_latest AS stars
        FROM plugins
        WHERE status = 'active' AND npm_package IS NOT NULL AND npm_package <> ''
        ORDER BY slug
        """
    ).fetchall()
    for row in rows:
        info = dict(row)
        package = str(info["npm_package"]).strip()
        if package and package not in by_package:
            by_package[package] = info

    candidates: list[dict[str, Any]] = []
    for package, info in by_package.items():
        daily = archive.get(package)
        if not isinstance(daily, dict):
            continue
        total = 0
        observed = 0
        last_day = ""
        for day, value in daily.items():
            if start <= day <= end:
                count = int(value or 0)
                if count > 0:
                    total += count
                    observed += 1
                    if day > last_day:
                        last_day = day
        if total <= 0:
            continue
        candidates.append({
            **info,
            "npm_package": package,
            "metric": total,
            "last_day": last_day,
            "observed_days": observed,
        })
    if not candidates:
        return {
            "kind": kind,
            "period": period,
            "status": "skipped",
            "reason": "该周期没有可用的 npm 下载数据。",
        }
    winner = min(
        candidates,
        key=lambda row: (
            -row["metric"],
            -(row["stars"] or 0),
            (row["name"] or "").lower(),
            row["slug"],
        ),
    )
    payload = _row_payload(
        winner, kind, period, winner["metric"], start,
        winner["last_day"] or end, winner["observed_days"],
    )
    status = _upsert(conn, payload, force)
    return {
        "kind": kind,
        "period": period,
        "status": status,
        "slug": payload["slug"],
        "metric": payload["metric"],
        "observed_days": payload["observed_days"],
    }


def _upsert(conn: sqlite3.Connection, payload: dict[str, Any], force: bool) -> str:
    columns = list(payload)
    placeholders = ", ".join("?" for _ in columns)
    sql = (
        f"INSERT INTO achievements ({', '.join(columns)}) VALUES ({placeholders}) "
        "ON CONFLICT (kind, period) DO UPDATE SET "
        + ", ".join(f"{key} = excluded.{key}" for key in columns if key not in ("kind", "period"))
    )
    if not force:
        sql = (
            f"INSERT OR IGNORE INTO achievements ({', '.join(columns)}) "
            f"VALUES ({placeholders})"
        )
    cursor = conn.execute(sql, [payload[key] for key in columns])
    return "settled" if cursor.rowcount else "already"


def settle(
    conn: sqlite3.Connection,
    npm_dir: str | Path | None = None,
    today: Date | None = None,
    force: bool = False,
    kinds: tuple[str, ...] | None = None,
) -> dict[str, Any]:
    """Settle the last complete month and year for the selected kinds."""
    day = today or datetime.now(timezone.utc).date()
    periods = _periods(day)
    selected = tuple(kinds or KINDS)
    for kind in selected:
        if kind not in KINDS:
            raise AchievementError(f"unknown achievement kind: {kind}")

    results: list[dict[str, Any]] = []
    for kind in selected:
        period, start, end = periods[kind]
        if kind in STAR_KINDS:
            result = _settle_star(conn, kind, period, start, end, force)
        else:
            result = _settle_download(conn, npm_dir, kind, period, start, end, force)
        results.append(result)
    return {"as_of": day.isoformat(), "results": results}


def list_achievements(conn: sqlite3.Connection, kind: str) -> dict[str, Any]:
    """Return settled champions, newest period first."""
    if kind not in KINDS:
        raise AchievementError(f"unknown achievement kind: {kind}")
    rows = conn.execute(
        "SELECT * FROM achievements WHERE kind = ? ORDER BY period DESC", (kind,)
    ).fetchall()
    items: list[dict[str, Any]] = []
    for row in rows:
        item = dict(row)
        item["badge"] = "champion"
        items.append(item)
    return {
        "board": "achievement",
        "kind": kind,
        "as_of": items[0]["period"] if items else None,
        "items": items,
        "reason": None if items else "冠军尚未结算；月度与年度冠军在周期结束后的第一天统计。",
    }
