"""一次性数据修正：早期「导入官网资讯」落在了超管默认租户，导致陇八味文章挂到陈香贵。

把已知 slug 的资讯迁回陇八味（tenant 1），仅在陇八味没有这些 slug 时迁移。
执行：python -m tools.fix_import_tenant（在 backend 目录下）
"""
from __future__ import annotations

from app.database import SessionLocal, init_db
from app.models.entities import NewsArticle

SITE_SLUGS = [
    "public-welfare-record",
    "store-manager-award",
    "food-safety-list",
    "gansu-procurement",
    "gaokao-free-noodles",
]


def main() -> None:
    init_db()
    db = SessionLocal()
    moved = 0
    try:
        for slug in SITE_SLUGS:
            rows = db.query(NewsArticle).filter(NewsArticle.slug == slug).all()
            target = next((r for r in rows if r.tenant_id == 1), None)
            if target is not None:
                continue
            source = next((r for r in rows if r.tenant_id != 1), None)
            if source is None:
                continue
            source.tenant_id = 1
            source.source_file = f"news/{slug}.html"
            moved += 1
        db.commit()
    finally:
        db.close()
    print(f"已迁移 {moved} 篇官网资讯回陇八味（tenant 1）")


if __name__ == "__main__":
    main()
