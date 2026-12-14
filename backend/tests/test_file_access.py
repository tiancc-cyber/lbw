"""文件管理权限：默认仅超管，客户管理员需申请并经超管审批。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

from fastapi.testclient import TestClient

from app.main import app
from tools.seed import main as seed


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def test_file_access_default_apply_and_approve():
    """第一期：文件浏览接口仅超管可用。客户申请/审批接口为二期预留——
    审批通过后授权字段生效，但浏览接口第一期不放开。"""
    seed()
    with TestClient(app) as client:
        admin = _login(client, "admin", TEST_PASSWORD)
        admin["X-Tenant-Id"] = "1"
        status = client.get("/api/files/access", headers=admin)
        assert status.status_code == 200, status.text
        data = status.json()
        assert data["allowed"] is False and data["granted"] is False
        assert data["role"] == "owner" and data["can_apply"] is True
        # 第一期：客户侧文件浏览接口一律拒绝
        assert client.get("/api/files", headers=admin).status_code == 403
        assert client.get("/api/files/read", headers=admin, params={"path": "index.html"}).status_code == 403

        # 编辑不能申请，理由太短也不能提交
        editor = _login(client, "editor", TEST_PASSWORD)
        editor["X-Tenant-Id"] = "1"
        assert client.post(
            "/api/files/access/apply", headers=editor, json={"reason": "我想改官网文件"}
        ).status_code == 403
        assert client.post(
            "/api/files/access/apply", headers=admin, json={"reason": "短"}
        ).status_code == 400

        applied = client.post(
            "/api/files/access/apply", headers=admin, json={"reason": "官网素材需要紧急替换"}
        )
        assert applied.status_code == 200, applied.text
        data = client.get("/api/files/access", headers=admin).json()
        assert data["request"]["status"] == "pending" and data["can_apply"] is False
        # 待审批期间不能重复提交
        assert client.post(
            "/api/files/access/apply", headers=admin, json={"reason": "再次申请"}
        ).status_code == 400

        # 超管默认拥有权限，能看到待审批列表
        super_admin = _login(client, "superadmin", TEST_PASSWORD)
        sp = client.get("/api/files/access", headers=super_admin).json()
        assert sp["allowed"] is True and sp["super_admin"] is True
        assert client.get("/api/files", headers=super_admin).status_code == 200

        pending = client.get(
            "/api/platform/file-access-requests", headers=super_admin,
            params={"status": "pending", "tenant_id": 1},
        )
        assert pending.status_code == 200, pending.text
        rows = pending.json()
        assert any(r["account"] == "admin" and r["tenant_name"] == "陇八味" for r in rows)
        rid = next(r["id"] for r in rows if r["account"] == "admin")

        approved = client.post(f"/api/platform/file-access-requests/{rid}/approve", headers=super_admin)
        assert approved.status_code == 200, approved.text
        # 审批通过后授权字段生效（二期放开即直接可用）
        data = client.get("/api/files/access", headers=admin).json()
        assert data["allowed"] is True and data["granted"] is True
        # 第一期门禁：即使已授权，文件浏览接口仍仅超管可用
        assert client.get("/api/files", headers=admin).status_code == 403
        # 已处理申请不能重复审批
        assert client.post(f"/api/platform/file-access-requests/{rid}/approve", headers=super_admin).status_code == 400


def test_file_access_reject_reapply_and_revoke():
    seed()
    with TestClient(app) as client:
        super_admin = _login(client, "superadmin", TEST_PASSWORD)
        cxg = _login(client, "chenxianggui", TEST_PASSWORD)
        cxg["X-Tenant-Id"] = "2"
        assert client.post(
            "/api/files/access/apply", headers=cxg, json={"reason": "需要核对官网图片资源"}
        ).status_code == 200

        pending = client.get(
            "/api/platform/file-access-requests", headers=super_admin,
            params={"status": "pending", "tenant_id": 2},
        ).json()
        rid = next(r["id"] for r in pending if r["account"] == "chenxianggui")
        rejected = client.post(
            f"/api/platform/file-access-requests/{rid}/reject", headers=super_admin,
            json={"review_note": "请先提交变更清单"},
        )
        assert rejected.status_code == 200, rejected.text
        data = client.get("/api/files/access", headers=cxg).json()
        assert data["request"]["status"] == "rejected"
        assert data["request"]["review_note"] == "请先提交变更清单"
        assert data["can_apply"] is True
        # 驳回后可以重新申请
        assert client.post(
            "/api/files/access/apply", headers=cxg, json={"reason": "已提交变更清单，申请核对资源"}
        ).status_code == 200

        # 超管在客户详情可直接授权，当前待审批单一并标记通过
        pending_again = client.get(
            "/api/platform/file-access-requests", headers=super_admin,
            params={"status": "pending", "tenant_id": 2},
        ).json()
        latest_id = next(r["id"] for r in pending_again if r["account"] == "chenxianggui")
        members = client.get("/api/platform/tenants/2/members", headers=super_admin).json()
        uid = next(m["id"] for m in members if m["account"] == "chenxianggui")
        granted = client.put(
            f"/api/platform/tenants/2/members/{uid}/file-access",
            headers=super_admin, json={"enabled": True},
        )
        assert granted.status_code == 200, granted.text
        assert client.get("/api/files/access", headers=cxg).json()["allowed"] is True
        all_requests = client.get("/api/platform/file-access-requests", headers=super_admin).json()
        assert any(r["id"] == latest_id and r["status"] == "approved" for r in all_requests)
        assert any(r["id"] == rid and r["status"] == "rejected" for r in all_requests)

        # 收回后立刻失效
        revoked = client.put(
            f"/api/platform/tenants/2/members/{uid}/file-access",
            headers=super_admin, json={"enabled": False},
        )
        assert revoked.status_code == 200
        assert client.get("/api/files/access", headers=cxg).json()["allowed"] is False
        assert client.get("/api/files", headers=cxg).status_code == 403

        # 编辑不能被授权
        members = client.get("/api/platform/tenants/1/members", headers=super_admin).json()
        editor_uid = next(m["id"] for m in members if m["account"] == "editor")
        denied = client.put(
            f"/api/platform/tenants/1/members/{editor_uid}/file-access",
            headers=super_admin, json={"enabled": True},
        )
        assert denied.status_code == 400, denied.text
