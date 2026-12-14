"""官网已有资讯导入与真实站点文件浏览测试。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.entities import NewsArticle
from tools.seed import main as seed

SITE_SLUGS = [
    "public-welfare-record",
    "store-manager-award",
    "food-safety-list",
    "gansu-procurement",
    "gaokao-free-noodles",
]


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _cleanup() -> None:
    db = SessionLocal()
    try:
        db.query(NewsArticle).filter(NewsArticle.slug.in_(SITE_SLUGS)).delete(synchronize_session=False)
        db.commit()
    finally:
        db.close()


def test_import_existing_site_articles(fake_site_root):
    seed()
    _cleanup()
    try:
        with TestClient(app) as client:
            headers = _login(client, "admin", TEST_PASSWORD)
            res = client.post("/api/articles/import-site", headers=headers)
            assert res.status_code == 200, res.text
            data = res.json()
            assert data["created"] == len(SITE_SLUGS), data
            assert data["total"] == len(SITE_SLUGS)

            articles = client.get("/api/articles", headers=headers).json()
            titles = [a["title"] for a in articles]
            assert any("高考" in t for t in titles)
            imported = next(a for a in articles if a["slug"] == "gaokao-free-noodles")
            assert imported["status"] == 3 and imported["source"] == "site"
            assert imported["body_md"] == ""  # 列表只带元数据，正文不入库

            # 详情按需从官网文件读回正文
            detail = client.get(f"/api/articles/{imported['id']}", headers=headers).json()
            assert "面向考生的服务" in detail["body_md"]
            assert "article-body" not in detail["body_html"]  # 只取正文片段

            db = SessionLocal()
            try:
                row = db.query(NewsArticle).filter(NewsArticle.slug == "gaokao-free-noodles").first()
                assert row.body_md == "" and row.body_html is None
            finally:
                db.close()

            # 幂等：重复导入不新增
            again = client.post("/api/articles/import-site", headers=headers)
            assert again.json()["created"] == 0
            assert again.json()["skipped"] == len(SITE_SLUGS)

            # 下架状态在强制导入后仍保留，不会被悄悄上架
            off = client.post(f"/api/articles/{imported['id']}/offline", headers=headers)
            assert off.status_code == 200 and off.json()["status"] == 4
            forced = client.post("/api/articles/import-site", params={"force": "true"}, headers=headers)
            assert forced.json()["updated"] == len(SITE_SLUGS) - 1  # 已下架的详情仅在后台归档
            rows = client.get("/api/articles", headers=headers).json()
            assert next(a for a in rows if a["slug"] == "gaokao-free-noodles")["status"] == 4
    finally:
        _cleanup()


def test_file_manager_uses_real_site_root(fake_site_root):
    seed()
    with TestClient(app) as client:
        headers = _login(client, "superadmin", TEST_PASSWORD)
        res = client.get("/api/files", headers=headers)
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["root_label"] == "官网站点根目录"
        names = [item["name"] for item in data["items"]]
        assert "assets" in names and "news" in names and "index.html" in names

        assets = client.get("/api/files", headers=headers, params={"path": "assets"})
        assert assets.status_code == 200
        assert [i["name"] for i in assets.json()["items"]].count("brand-logo.png") >= 1

        img = client.get("/api/files/preview", headers=headers,
                         params={"path": "assets/brand-logo.png"})
        assert img.status_code == 200
        assert img.headers["content-type"].startswith("image/")
