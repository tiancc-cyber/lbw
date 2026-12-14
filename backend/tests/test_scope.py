"""多租户资讯/文件作用域与官网地址持久化测试。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

from fastapi.testclient import TestClient

from app.main import app
from tools.seed import main as seed


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_super_admin_sees_all_platform_articles():
    seed()
    with TestClient(app) as client:
        sup = _login(client, "superadmin", TEST_PASSWORD)
        res = client.get("/api/articles", params={"all": "true"}, headers=sup)
        assert res.status_code == 200, res.text
        rows = res.json()
        if rows:
            assert {"tenant_id", "tenant_name"} <= set(rows[0].keys())

        # 平台视角按租户过滤
        res = client.get("/api/articles", params={"all": "true", "tenant_id": 1}, headers=sup)
        assert res.status_code == 200
        assert all(a["tenant_id"] == 1 for a in res.json())

        # 普通用户不能跨租户查看
        admin = _login(client, "admin", TEST_PASSWORD)
        res = client.get("/api/articles", params={"all": "true"}, headers=admin)
        assert res.status_code == 403
        res = client.get("/api/articles", params={"tenant_id": 2}, headers=admin)
        assert res.status_code == 403


def test_import_requires_tenant_site_source(fake_site_root):
    seed()  # tenant 1 已配 source_path（fixture 指向临时站点），tenant 2 未配置
    with TestClient(app) as client:
        sup = _login(client, "superadmin", TEST_PASSWORD)
        # 陈香贵没配官网文件地址：不允许把陇八味的文章导进去
        res = client.post("/api/articles/import-site", params={"tenant_id": 2}, headers=sup)
        assert res.status_code == 400
        assert "官网文件地址" in res.json()["detail"]

        # 陇八味按自己的地址导入，资讯带上源文件路径
        res = client.post("/api/articles/import-site", params={"tenant_id": 1}, headers=sup)
        assert res.status_code == 200, res.text
        assert res.json()["tenant_id"] == 1

        rows = client.get("/api/articles", params={"all": "true", "tenant_id": 1}, headers=sup).json()
        imported = [a for a in rows if a["slug"] == "gaokao-free-noodles"]
        assert imported and imported[0]["source_file"] == "news/gaokao-free-noodles.html"
        assert imported[0]["tenant_name"] == "陇八味"


def test_file_manager_root_follows_tenant(fake_site_root):
    seed()
    with TestClient(app) as client:
        sup = _login(client, "superadmin", TEST_PASSWORD)
        res = client.get("/api/files", params={"tenant_id": 1}, headers=sup)
        assert res.status_code == 200
        data = res.json()
        assert data["tenant_name"] == "陇八味"
        assert data["root_label"] == "官网站点根目录"
        assert {"assets", "news", "index.html"} <= {i["name"] for i in data["items"]}

        # 未配置地址的租户：明确提示走默认目录
        res = client.get("/api/files", params={"tenant_id": 2}, headers=sup)
        assert res.status_code == 200
        assert "默认" in res.json()["root_label"]

        # 客户管理员不能切到别人的官网目录
        admin = _login(client, "admin", TEST_PASSWORD)
        res = client.get("/api/files", params={"tenant_id": 2}, headers=admin)
        assert res.status_code == 403


def test_site_config_stores_source_address():
    seed()
    with TestClient(app) as client:
        admin = _login(client, "admin", TEST_PASSWORD)
        res = client.get("/api/site", headers=admin)
        assert res.status_code == 200
        assert res.json()["source_path"]


def test_private_article_and_site_scope(fake_site_root):
    seed()
    with TestClient(app) as client:
        one = _login(client, "admin", TEST_PASSWORD)
        two = _login(client, "chenxianggui", TEST_PASSWORD)
        payload = {"title": "第二家独立草稿", "body_md": "仅第二家可见"}
        created = client.post("/api/articles", headers=two, json=payload)
        assert created.status_code == 201, created.text
        aid = created.json()["id"]
        assert client.get(f"/api/articles/{aid}", headers=one).status_code == 404
        assert client.delete(f"/api/articles/{aid}", headers=one).status_code == 404
        assert client.post("/api/articles/preview", headers=one, json={**payload, "article_id": aid}).status_code == 404
        assert all(x["tenant_id"] == 2 for x in client.get("/api/articles", headers=two).json())
        doc = client.post("/api/articles/preview", headers=two, json=payload).json()["html"]
        assert "草稿预览" in doc and "陇八味" not in doc
        site = client.get("/api/site", headers=one).json()
        assert client.put("/api/site", headers=two, json=site).status_code == 403
        assert client.get("/api/site", headers=two).json()["source_path"] is None
        assert client.post("/api/auth/switch-tenant", headers=two, json={"tenant_id": 1}).status_code == 403
