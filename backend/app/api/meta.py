"""Share/embed endpoints: SVG badge, OG image and RSS feed.

Everything here is derived from the same snapshot data as the API; nothing is
stored separately, so a board change is reflected on the next request.

OG sharing uses a single pre-made brand card (``backend/assets/og/``, rendered
by :mod:`backend.app.og_card`) served for every ``/og/*`` request. The old
per-plugin PIL pipeline peaked at 10-15 MB per crawler request and drove the
1G server into OOM; a static FileResponse costs nothing and Cloudflare caches
it at the edge anyway.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import FileResponse, Response

from ..db import connect
from ..services import changelog as changelog_service
from ..services import ranking

router = APIRouter(tags=["meta"], include_in_schema=False)

BLUE = "#4cc9f0"
INK = "#070b10"
WHITE = "#dbe6f3"


def get_conn(request: Request):
    settings = request.app.state.settings
    conn = connect(settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def _badge_svg(label: str, value: str) -> Response:
    width = 96 + 7 * max(len(label), 0) + 8 * len(value)
    label_w = width - (18 + 7 * len(value))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="24" role="img" aria-label="{xml_escape(label)}: {xml_escape(value)}">
<linearGradient id="s" x2="0" y2="100%"><stop offset="0" stop-color="#1c2735"/><stop offset="1" stop-color="#0e141c"/></linearGradient>
<rect width="{width}" height="24" rx="4" fill="url(#s)"/>
<rect x="{label_w}" width="{width - label_w}" height="24" rx="4" fill="{INK}"/>
<rect x="{label_w}" width="6" height="24" fill="{INK}"/>
<g font-family="Verdana,DejaVu Sans,Geneva,sans-serif" font-size="11" fill="{WHITE}">
<text x="8" y="16">{xml_escape(label)}</text>
<text x="{label_w + 8}" y="16" fill="{BLUE}" font-weight="bold">{xml_escape(value)}</text>
</g>
</svg>"""
    return Response(content=svg, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=900"})


@router.get("/badge/{slug}.svg")
def badge(slug: str, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    detail = ranking.plugin_detail(conn, slug)
    if detail is None:
        return _badge_svg("HarnessPack", "not listed")
    if detail["status"] == "exited":
        return _badge_svg("HarnessPack", "exited")
    if not detail["available"] or detail["stars"] is None:
        return _badge_svg("HarnessPack", "unavailable")
    parts = [f"#{detail['rank_total']}" if detail["rank_total"] else "unranked"]
    if detail.get("delta"):
        parts.append(f"{detail['delta']:+d}")
    return _badge_svg("HarnessPack", " · ".join(parts))


_OG_MIME = {"png": "image/png", "webp": "image/webp"}

# Pre-made brand card (regenerate with `python -m app.og_card` from backend/).
_OG_CARD_DIR = Path(__file__).resolve().parents[2] / "assets" / "og"


@router.get("/og/{stub}")
def og_card(stub: str) -> Response:
    """Serve the static card for every /og/<name>.<ext> request.

    ``stub`` covers the historical URLs (``site.webp``/``site.png``) and every
    per-plugin ``<slug>.webp``/``<slug>.png`` link already circulating in the
    wild -- they all get the same card, so meta tags never need a per-plugin
    render. Unknown extensions 404.
    """
    ext = stub.rsplit(".", 1)[-1].lower() if "." in stub else ""
    if ext not in _OG_MIME:
        raise HTTPException(status_code=404, detail="not found")
    path = _OG_CARD_DIR / f"card.{ext}"
    if not path.is_file():
        raise HTTPException(status_code=404, detail="card missing")
    return FileResponse(
        path,
        media_type=_OG_MIME[ext],
        headers={"Cache-Control": "public, max-age=86400"},
    )


@router.get("/feed.xml")
def feed(request: Request, conn: sqlite3.Connection = Depends(get_conn)) -> Response:
    base = request.app.state.settings.base_url.rstrip("/")
    day = ranking.latest_date(conn)
    items: list[str] = []

    if day:
        velocity = ranking.get_board(conn, "velocity")["items"][:20]
        published = datetime.fromisoformat(f"{day}T00:10:00+00:00")
        for item in velocity:
            title = f"{item['name']} 今日 +{item['delta']} star"
            link = f"{base}/plugins/{item['slug']}"
            items.append(
                "<item>"
                f"<title>{xml_escape(title)}</title>"
                f"<link>{xml_escape(link)}</link>"
                f"<guid isPermaLink=\"false\">hp-{xml_escape(item['slug'])}-{xml_escape(day)}</guid>"
                f"<pubDate>{format_datetime(published)}</pubDate>"
                f"<description>{xml_escape(item['description'] or '')}</description>"
                "</item>"
            )

    for entry in changelog_service.recent(limit=5):
        at = entry.get("at") or ""
        try:
            stamp = datetime.fromisoformat(at)
        except ValueError:
            stamp = datetime.now(timezone.utc)
        title = (
            f"名单更新：+{entry.get('added', 0)} / -{entry.get('removed', 0)}"
            f" / ~{entry.get('changed', 0)}"
        )
        items.append(
            "<item>"
            f"<title>{xml_escape(title)}</title>"
            f"<link>{xml_escape(base + '/changelog')}</link>"
            f"<guid isPermaLink=\"false\">hp-changelog-{xml_escape(at)}</guid>"
            f"<pubDate>{format_datetime(stamp)}</pubDate>"
            "<description>上游清单同步结果</description>"
            "</item>"
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<rss version="2.0"><channel>'
        "<title>HarnessPack · DSH 插件榜单</title>"
        f"<link>{xml_escape(base)}/</link>"
        "<description>每日一次 GitHub star 快照，按真实增量排名</description>"
        "<language>zh-CN</language>"
        + "".join(items)
        + "</channel></rss>"
    )
    return Response(content=xml, media_type="application/rss+xml; charset=utf-8", headers={"Cache-Control": "public, max-age=900"})
