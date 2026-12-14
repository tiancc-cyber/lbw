"""端到端冒烟：登录 → 建资讯 → 发布到官网文件 → 下架从静态包移除。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

from fastapi.testclient import TestClient

from app.config import settings
from app.database import SessionLocal
from app.main import app
from app.models.entities import NewsArticle
from app.services.site_source import site_root_for_tenant
from tools.seed import main as seed


def test_full_pipeline(fake_site_root):
    seed()
    db = SessionLocal()
    try:
        root = site_root_for_tenant(db, 1)
    finally:
        db.close()

    slug = None
    try:
        with TestClient(app) as client:
            login = client.post("/api/auth/login", json={"account": "admin", "password": TEST_PASSWORD})
            assert login.status_code == 200, login.text
            token = login.json()["access_token"]
            headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": "1"}

            created = client.post("/api/articles", headers=headers, json={
                "title": "冒烟测试：新增门店公告",
                "body_md": "## 结论\n\n门店数从 26 家增至 27 家。\n\n<script>alert(1)</script>",
                "category": "品牌动态",
            })
            assert created.status_code == 201, created.text
            article = created.json()
            slug = article["slug"]
            assert "<script>" not in article["body_html"]

            published = client.post(f"/api/articles/{article['id']}/publish", headers=headers)
            assert published.status_code == 200, published.text
            final_status = published.json()["status"]
            for _ in range(30):
                if final_status == 3:
                    break
                final_status = client.get(f"/api/articles/{article['id']}", headers=headers).json()["status"]
            assert final_status == 3, final_status

            # 正文已写成官网详情页文件，详情接口从文件读回；数据库不再留副本
            detail = client.get(f"/api/articles/{article['id']}", headers=headers).json()
            assert "门店数从 26 家增至 27 家" in detail["body_md"]
            assert detail["source"] == "site" and detail["source_file"] == f"news/{slug}.html"
            source_file = root / "news" / f"{slug}.html"
            assert source_file.is_file() and "门店数从 26 家增至 27 家" in source_file.read_text(encoding="utf-8")
            db2 = SessionLocal()
            try:
                row = db2.query(NewsArticle).filter(NewsArticle.id == article["id"]).first()
                assert row.body_md == "" and row.body_html is None
            finally:
                db2.close()

            package = settings.path(settings.deploy_local_dir) / "site"
            # 发布后 sitemap 含该篇 URL，且全站栏目（stores）仍在
            sitemap = (package / "sitemap.xml").read_text(encoding="utf-8")
            assert f"https://dstx-lbw.com/news/{slug}.html" in sitemap
            assert "https://dstx-lbw.com/stores/index.html" in sitemap
            list_html = (package / "news" / "index.html").read_text(encoding="utf-8")
            assert "冒烟测试：新增门店公告" in list_html
            assert (package / "news" / f"{slug}.html").exists()
            home_html = (package / "index.html").read_text(encoding="utf-8")
            assert "冒烟测试：新增门店公告" in home_html

            # 哨兵：若下架走整站替换会被清掉；增量更新必须让它原样留下
            sentinel = package / "_offline_incremental_sentinel.txt"
            sentinel.write_text("keep", encoding="utf-8")

            # 直接打开官网目录和部署预览目录，都应看到相同的下架结果。
            off = client.post(f"/api/articles/{article['id']}/offline", headers=headers)
            assert off.status_code == 200 and off.json()["status"] == 4
            assert not source_file.exists()
            for rel in ("index.html", "news/index.html", "sitemap.xml"):
                assert slug not in (root / rel).read_text(encoding="utf-8")
            url = f"/api/articles/{article['id']}"
            archived = client.get(url, headers=headers).json()
            assert "门店数从 26 家增至 27 家" in archived["body_md"]
            assert client.put(url, headers=headers, json={"body_md": "归档期间的修改"}).status_code == 200
            assert not source_file.exists()
            # 旧版本已下架记录可能仍留在公开目录，再次下架应清理，且不覆盖更新后的归档。
            source_file.write_text("旧版残留", encoding="utf-8")
            assert client.post(url + "/offline", headers=headers).status_code == 200
            assert not source_file.exists()
            assert "归档期间的修改" in client.get(url, headers=headers).json()["body_md"]
            list_html = (package / "news" / "index.html").read_text(encoding="utf-8")
            assert "冒烟测试：新增门店公告" not in list_html
            assert not (package / "news" / f"{slug}.html").exists(), "下架后静态包不应再含详情页"
            home_html = (package / "index.html").read_text(encoding="utf-8")
            assert "冒烟测试：新增门店公告" not in home_html
            # 下架同步 sitemap：该篇 URL 移除，但其余全站条目不受影响
            sitemap = (package / "sitemap.xml").read_text(encoding="utf-8")
            assert f"https://dstx-lbw.com/news/{slug}.html" not in sitemap
            assert "https://dstx-lbw.com/stores/index.html" in sitemap
            assert sentinel.is_file(), "下架必须增量更新，不得整站替换部署目录"
            sentinel.unlink()

            # 重新上架恢复原地址和最新归档。
            again = client.post(f"/api/articles/{article['id']}/publish", headers=headers)
            assert again.status_code == 200, again.text
            final_status = again.json()["status"]
            for _ in range(30):
                if final_status == 3:
                    break
                final_status = client.get(f"/api/articles/{article['id']}", headers=headers).json()["status"]
            assert final_status == 3
            assert "归档期间的修改" in source_file.read_text(encoding="utf-8")
            for rel in ("index.html", "news/index.html", "sitemap.xml"):
                assert slug in (root / rel).read_text(encoding="utf-8")
            list_html = (package / "news" / "index.html").read_text(encoding="utf-8")
            assert "冒烟测试：新增门店公告" in list_html, "重新上架后应回到官网列表"
            sitemap = (package / "sitemap.xml").read_text(encoding="utf-8")
            assert f"https://dstx-lbw.com/news/{slug}.html" in sitemap, "重新上架后应回到 sitemap"
    finally:
        if slug:
            (root / "news" / f"{slug}.html").unlink(missing_ok=True)
            db3 = SessionLocal()
            try:
                row = db3.query(NewsArticle).filter(NewsArticle.slug == slug).first()
                if row:
                    db3.delete(row)
                    db3.commit()
            finally:
                db3.close()


def test_upload_publish_and_failed_offline(fake_site_root, monkeypatch):
    from app.deploy import get_deploy_target

    seed()
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={"account": "admin", "password": TEST_PASSWORD}).json()["access_token"]
        client.headers.update({"Authorization": f"Bearer {token}"})
        picture = (fake_site_root / "assets/brand-logo.png").read_bytes()
        uploads = [client.post("/api/site/upload", files={"file": ("paste.png", picture, "image/png")}).json()
                   for _ in range(2)]
        assert uploads[0]["key"] != uploads[1]["key"]
        draft = client.post("/api/articles", json={
            "title": "图文回归", "body_md": f"新店开业\n\n![]({uploads[0]['url']})", "cover_key": uploads[1]["key"],
        }).json()
        url = f"/api/articles/{draft['id']}"
        assert client.post(url + "/offline").status_code == 409
        target = get_deploy_target()
        real_patch = target.patch

        def fail(*args, **kwargs):
            raise OSError("模拟部署目录不可写")

        try:
            monkeypatch.setattr(target, "patch", fail)
            assert client.post(url + "/publish").status_code == 502
            assert client.get(url).json()["status"] == 2
            assert not (fake_site_root / "news" / f"{draft['slug']}.html").exists()
            monkeypatch.setattr(target, "patch", real_patch)
            result = client.post(url + "/publish")
            assert result.status_code == 200 and result.json()["status"] == 3
            package = settings.path(settings.deploy_local_dir) / "site"
            detail = package / result.json()["source_file"]
            assert "images/inline-" in detail.read_text() and "/files/covers/" not in detail.read_text()
            assert (package / "assets" / uploads[1]["key"].split("/")[-1]).read_bytes() == picture
            assert "images/inline-" in client.get(url).json()["body_md"]
            assert (fake_site_root / result.json()["source_file"]).read_bytes() == detail.read_bytes()
            assert any((fake_site_root / "news/images").glob("inline-*.png"))
            monkeypatch.setattr(target, "patch", fail)
            assert client.post(url + "/offline").status_code == 502
            assert client.get(url).json()["status"] == 3 and detail.is_file()
            assert (fake_site_root / result.json()["source_file"]).is_file()
            assert draft["slug"] in (fake_site_root / "news/index.html").read_text()
            monkeypatch.setattr(target, "patch", real_patch)
            assert client.post(url + "/offline").status_code == 200
            assert not detail.exists()
        finally:
            with SessionLocal.begin() as db:
                db.query(NewsArticle).filter(NewsArticle.id == draft["id"]).delete()


def test_ftp_offline_restores_previous_files_on_failure(monkeypatch):
    from ftplib import error_perm
    import pytest
    from app.deploy import ftp

    class FakeFTP:
        def __init__(self):
            self.files = {"/site/index.html": b"home", "/site/news/index.html": b"list",
                          "/site/news/example.html": b"detail"}

        def connect(self, *args, **kwargs): pass
        def login(self, *args): pass
        def pwd(self): return "/"
        def cwd(self, path): pass
        def quit(self): pass
        def delete(self, path): del self.files[path]

        def nlst(self, folder):
            return [name for name in self.files if name.rsplit("/", 1)[0] == folder]

        def storbinary(self, cmd, fh):
            self.files[cmd.removeprefix("STOR ")] = fh.read()

        def rename(self, src, dest):
            if src.endswith(".new") and dest == "/site/index.html":
                raise error_perm("550 permission denied")
            self.files[dest] = self.files.pop(src)

    server = FakeFTP()
    original = server.files.copy()
    monkeypatch.setattr(ftp, "FTP", lambda: server)
    with pytest.raises(error_perm):
        ftp.FtpDeployTarget().patch("site", {"news/index.html": b"new list", "index.html": b"new home"},
                                    ["news/example.html"], {"host": "test", "username": "test", "password": ""})
    assert server.files == original

def test_ftp_news_lifecycle_and_switch_from_local(fake_site_root, monkeypatch):
    from ftplib import error_perm
    from app.deploy import ftp
    from app.services import deploy_service

    class RemoteSite:
        def __init__(self):
            self.files = {"/www/news/index.html": b"list", "/www/index.html": b"home",
                          "/www/stores/index.html": b"stores"}
            self.corrupt_read = False

        def connect(self, *args, **kwargs): pass
        def login(self, *args): pass
        def pwd(self): return "/"
        def cwd(self, path): pass
        def quit(self): pass

        def nlst(self, folder):
            return [name.rsplit("/", 1)[1] for name in self.files if name.rsplit("/", 1)[0] == folder]

        def storbinary(self, cmd, fh):
            self.files[cmd.removeprefix("STOR ")] = fh.read()

        def retrbinary(self, cmd, callback):
            callback(b"truncated" if self.corrupt_read else self.files[cmd.removeprefix("RETR ")])

        def rename(self, src, dest):
            if src not in self.files:
                raise error_perm("550 absent")
            self.files[dest] = self.files.pop(src)

        def delete(self, path):
            del self.files[path]

    seed()
    server = RemoteSite()
    credential = {"host": "test", "username": "test", "password": "", "remote_path": "/www"}
    monkeypatch.setattr(ftp, "FTP", lambda: server)
    monkeypatch.setattr(settings, "deploy_driver", "ftp")
    monkeypatch.setattr(deploy_service, "_ftp_credential", lambda db, tenant_id: credential)
    monkeypatch.setattr(deploy_service, "get_deploy_target", ftp.FtpDeployTarget)
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"account": "admin", "password": TEST_PASSWORD})
        client.headers.update({"Authorization": "Bearer " + login.json()["access_token"]})
        articles = []

        def publish(title):
            item = client.post("/api/articles", json={
                "title": title, "body_md": "正文内容", "publish_date": "2030-01-01T12:00:00",
            }).json()
            articles.append(item)
            url = f"/api/articles/{item['id']}"
            assert client.post(url + "/publish").json()["status"] == 3
            return url, item["slug"]

        try:
            url, slug = publish("官网首发")
            path = f"/www/news/{slug}.html"
            previous = server.files.copy()
            server.corrupt_read = True
            assert client.post(url + "/offline").status_code == 502
            assert server.files == previous and client.get(url).json()["status"] == 3
            server.corrupt_read = False
            assert client.post(url + "/offline").json()["status"] == 4
            assert path not in server.files
            for rel in ("index.html", "news/index.html", "sitemap.xml"):
                assert slug.encode() not in server.files["/www/" + rel]
                assert (fake_site_root / rel).read_bytes() == server.files["/www/" + rel]
            assert client.put(url, json={"body_md": "归档修订"}).status_code == 200
            assert path not in server.files
            # 模拟切换 FTP 目标后另一台服务器上仍有旧页面。
            server.files[path] = b"stale"
            publish("切换环境后同步")
            assert path not in server.files
            assert client.post(url + "/publish").json()["status"] == 3
            assert "归档修订" in server.files[path].decode()
            for rel in ("index.html", "news/index.html", "sitemap.xml"):
                assert slug.encode() in server.files["/www/" + rel]
            assert server.files["/www/stores/index.html"] == b"stores"
            assert not any(p.endswith((".new", ".bak")) for p in server.files)
        finally:
            with SessionLocal.begin() as db:
                db.query(NewsArticle).filter(NewsArticle.id.in_([a["id"] for a in articles])).delete()
