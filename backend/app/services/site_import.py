"""把官网 news/ 目录里已有的静态文章登记到后台索引。

正文以官网文件为真源：导入只写 slug/标题/分类/日期/摘要等元数据，
body_md/body_html 留空，详情/编辑时按需读文件，不再复制正文进数据库。
已下架（status=4）的文章在强制导入时保留下架状态，不会被悄悄上架。
"""
from __future__ import annotations

from pathlib import Path

from sqlalchemy.orm import Session

from ..models.entities import NewsArticle
from .news_source import scan_site_articles
from .site_source import site_root_for_tenant


def import_site_articles(
    db: Session,
    tenant_id: int,
    source_dir: Path | None = None,
    force: bool = False,
) -> dict:
    root = source_dir or site_root_for_tenant(db, tenant_id)
    cards = scan_site_articles(root)

    created = updated = skipped = 0
    titles: list[str] = []
    for item in cards:
        slug = item["slug"]
        existing = db.query(NewsArticle).filter(
            NewsArticle.tenant_id == tenant_id, NewsArticle.slug == slug
        ).first()
        if existing is not None and not force:
            skipped += 1
            continue

        values = {
            "title": item["title"],
            "category": item["category"],
            "summary": item["summary"],
            "cover_key": item["cover"],
            "source_file": item["source_file"],
            "publish_date": item["publish_date"],
            "body_md": "",  # 正文留在官网文件里，库内不留副本
            "body_html": None,
            "status": 3,  # 官网已上线
            "source": "site",
        }
        if existing is not None and existing.status == 4:
            values["status"] = 4  # 下架状态不被导入覆盖

        if existing is not None:
            for key, value in values.items():
                setattr(existing, key, value)
            updated += 1
        else:
            db.add(NewsArticle(
                tenant_id=tenant_id, slug=slug, layout_key="standard", **values
            ))
            created += 1
        titles.append(item["title"])

    db.commit()
    return {
        "created": created,
        "updated": updated,
        "skipped": skipped,
        "total": len(cards),
        "titles": titles,
        "source": str(root),
    }
