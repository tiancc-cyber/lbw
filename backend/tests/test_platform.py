"""平台管理员与普通用户的权限隔离测试。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

from fastapi.testclient import TestClient

from app.main import app
from tools.seed import main as seed


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    token = res.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def test_platform_admin_sees_all_tenants():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "superadmin", TEST_PASSWORD)
        res = client.get("/api/platform/tenants", headers=headers)
        assert res.status_code == 200, res.text
        names = [t["name"] for t in res.json()]
        assert "陇八味" in names and "陈香贵" in names

        overview = client.get("/api/platform/overview", headers=headers)
        assert overview.status_code == 200
        assert overview.json()["tenant_count"] >= 2

        # 默认只看平台自有用户（客户成员归到客户详情管理）
        users = client.get("/api/platform/users", headers=headers)
        assert users.status_code == 200
        accounts = [u["account"] for u in users.json()]
        assert "superadmin" in accounts
        assert "admin" not in accounts and "chenxianggui" not in accounts
        # scope=all 可查看全部用户
        all_users = client.get("/api/platform/users", headers=headers, params={"scope": "all"})
        assert all_users.status_code == 200
        all_accounts = [u["account"] for u in all_users.json()]
        assert "admin" in all_accounts and "chenxianggui" in all_accounts


def test_normal_user_cannot_access_platform_api():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "admin", TEST_PASSWORD)
        for path in ("/api/platform/tenants", "/api/platform/users", "/api/platform/overview"):
            res = client.get(path, headers=headers)
            assert res.status_code == 403, (path, res.text)


def test_tenant_isolation_still_holds():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "admin", TEST_PASSWORD)
        headers["X-Tenant-Id"] = "2"
        res = client.get("/api/articles", headers=headers)
        assert res.status_code == 403, res.text


def test_super_admin_can_switch_tenant():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "superadmin", TEST_PASSWORD)
        res = client.post("/api/auth/switch-tenant", headers=headers, json={"tenant_id": 2})
        assert res.status_code == 200, res.text
        assert res.json()["current_tenant"] == 2
        new_headers = {"Authorization": f"Bearer {res.json()['access_token']}", "X-Tenant-Id": "2"}
        articles = client.get("/api/articles", headers=new_headers)
        assert articles.status_code == 200, articles.text


def test_customer_overview_requires_platform_admin():
    seed()
    with TestClient(app) as client:
        normal = _login(client, "admin", TEST_PASSWORD)
        for path in ("/api/platform/customers", "/api/platform/tenants/1/config"):
            res = client.get(path, headers=normal)
            assert res.status_code == 403, (path, res.text)

        admin_headers = _login(client, "superadmin", TEST_PASSWORD)
        res = client.get("/api/platform/customers", headers=admin_headers)
        assert res.status_code == 200, res.text
        customers = {c["name"]: c for c in res.json()}
        assert "陇八味" in customers and "陈香贵" in customers
        assert customers["陇八味"]["site_name"] == "陇八味兰州牛肉面官网"
        assert "password" not in str(res.json()).lower()

        cfg = client.get("/api/platform/tenants/1/config", headers=admin_headers)
        assert cfg.status_code == 200, cfg.text
        body = cfg.json()
        assert body["site"]["site_name"] == "陇八味兰州牛肉面官网"
        assert not body["ftp"] or "password_enc" not in body["ftp"]


def test_super_admin_login_has_default_tenant():
    seed()
    with TestClient(app) as client:
        res = client.post("/api/auth/login", json={"account": "superadmin", "password": TEST_PASSWORD})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["is_super_admin"] is True
        assert data["current_tenant"] is not None, "超管必须有默认租户，否则工作台报错"
        assert len(data["tenants"]) >= 1


def test_tenant_can_create_own_user():
    import uuid
    seed()
    account = f"member_{uuid.uuid4().hex[:8]}"
    with TestClient(app) as client:
        headers = _login(client, "admin", TEST_PASSWORD)
        headers["X-Tenant-Id"] = "1"
        res = client.post("/api/tenant-users", headers=headers, json={
            "account": account, "password": "test123456",
            "display_name": "新成员", "role": "editor",
        })
        assert res.status_code == 200, res.text
        assert res.json()["role"] == "editor"
        listing = client.get("/api/tenant-users", headers=headers)
        assert any(u["account"] == account for u in listing.json())


def test_tenant_cannot_see_other_tenant_users():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "admin", TEST_PASSWORD)
        headers["X-Tenant-Id"] = "2"  # 不属于该租户
        res = client.get("/api/tenant-users", headers=headers)
        assert res.status_code == 403


def test_platform_branding_separate_from_tenant():
    """超管平台品牌与客户品牌必须分离，后台名称不能回退到官网名。"""
    seed()
    with TestClient(app) as client:
        super_headers = _login(client, "superadmin", TEST_PASSWORD)
        # 平台视角是独立的平台品牌，默认不含客户官网名
        res = client.get("/api/auth/me", headers=super_headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["platform_branding"]["platform_name"] == "内容运营平台"
        assert body["platform_branding"]["primary_color"].startswith("#")

        # 客户后台品牌取 brand_name，不是 site_name（官网名）
        admin_headers = _login(client, "admin", TEST_PASSWORD)
        me = client.get("/api/auth/me", headers=admin_headers).json()
        assert me["tenant_branding"]["platform_name"] == "陇八味"
        assert "牛肉面官网" not in me["tenant_branding"]["platform_name"]

        # 超管可修改平台品牌并持久化
        res = client.put("/api/platform/branding", headers=super_headers, json={
            "platform_name": "我的运营台", "primary_color": "#ff0000",
        })
        assert res.status_code == 200, res.text
        assert res.json()["platform_name"] == "我的运营台"
        assert client.get("/api/platform/branding", headers=super_headers).json()["primary_color"] == "#ff0000"
        # 还原避免影响其他测试
        client.put("/api/platform/branding", headers=super_headers, json={
            "platform_name": "内容运营平台", "primary_color": "#2563eb",
        })


def test_platform_manages_tenant_members():
    import uuid
    seed()
    account = f"pmember_{uuid.uuid4().hex[:8]}"
    with TestClient(app) as client:
        headers = _login(client, "superadmin", TEST_PASSWORD)
        res = client.post("/api/platform/tenants/1/members", headers=headers, json={
            "account": account, "password": "test123456", "display_name": "平台建的客户成员", "role": "editor",
        })
        assert res.status_code == 200, res.text
        uid = res.json()["id"]
        members = client.get("/api/platform/tenants/1/members", headers=headers).json()
        assert any(m["account"] == account for m in members)
        # 改角色
        res = client.put(f"/api/platform/tenants/1/members/{uid}/role", headers=headers, json={"role": "admin"})
        assert res.status_code == 200 and res.json()["role"] == "admin"
        # 移除
        res = client.delete(f"/api/platform/tenants/1/members/{uid}", headers=headers)
        assert res.status_code == 200
        assert not any(m["account"] == account for m in client.get("/api/platform/tenants/1/members", headers=headers).json())
        # 清理用户本体，避免残留账号被归类为平台自有用户
        from app.database import SessionLocal
        from app.models.entities import User as _User
        db = SessionLocal()
        db.query(_User).filter(_User.account == account).delete()
        db.commit()
        db.close()


def test_file_list_returns_root_label():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "superadmin", TEST_PASSWORD)
        headers["X-Tenant-Id"] = "1"
        res = client.get("/api/files", headers=headers)
        assert res.status_code == 200, res.text
        assert res.json()["root_label"], "文件列表应返回站点根目录标识"


def test_file_list_and_edit():
    seed()
    with TestClient(app) as client:
        headers = _login(client, "superadmin", TEST_PASSWORD)
        headers["X-Tenant-Id"] = "1"
        res = client.get("/api/files", headers=headers)
        assert res.status_code == 200, res.text
        assert isinstance(res.json()["items"], list)
        # 读取一个生成好的静态文件
        files = res.json()["items"]
        html = [f for f in files if f["name"].endswith(".html")]
        if html:
            read = client.get("/api/files/read", headers=headers, params={"path": html[0]["path"]})
            assert read.status_code == 200, read.text
            assert "<html" in read.json()["content"].lower() or "<!doctype" in read.json()["content"].lower()
