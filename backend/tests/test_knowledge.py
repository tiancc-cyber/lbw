"""企业知识库：租户隔离 + 角色权限。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.entities import KnowledgeDoc
from tools.seed import main as seed


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _cleanup() -> None:
    db = SessionLocal()
    try:
        db.query(KnowledgeDoc).delete()
        db.commit()
    finally:
        db.close()


def test_knowledge_tenant_isolation_and_roles():
    seed()
    _cleanup()
    try:
        with TestClient(app) as client:
            sup = _login(client, "superadmin", TEST_PASSWORD)
            admin = _login(client, "admin", TEST_PASSWORD)  # 陇八味 owner
            viewer = _login(client, "viewer", TEST_PASSWORD)

            # 建条目（owner）
            res = client.post("/api/knowledge", headers=admin, json={
                "title": "测试简介", "category": "公司简介", "content_md": "内容",
                "keywords": [" 陇八味 ", "测试", "测试"],
            })
            assert res.status_code == 201, res.text
            doc = res.json()
            assert doc["keywords"] == ["陇八味", "测试"]  # 关键词去重清洗
            assert doc["tenant_id"] == 1

            # 企业只能看自己的
            rows = client.get("/api/knowledge", headers=admin).json()
            assert all(r["tenant_id"] == 1 for r in rows)

            # 普通用户不能跨租户查看全部
            assert client.get("/api/knowledge", params={"all": "true"}, headers=admin).status_code == 403

            # viewer 只读
            assert client.get("/api/knowledge", headers=viewer).status_code == 200
            assert client.post("/api/knowledge", headers=viewer, json={
                "title": "x", "content_md": "x"}).status_code == 403

            # 编辑与软删除
            res = client.put(f"/api/knowledge/{doc['id']}", headers=admin, json={"status": 0})
            assert res.status_code == 200 and res.json()["status"] == 0
            assert client.delete(f"/api/knowledge/{doc['id']}", headers=admin).status_code == 200

            # 超管平台视角跨租户查看 + 指定租户创建
            res = client.post("/api/knowledge", headers=sup, params={"tenant_id": 2},
                              json={"title": "陈香贵简介", "category": "公司简介", "content_md": "x"})
            assert res.status_code == 201 and res.json()["tenant_id"] == 2
            rows = client.get("/api/knowledge", params={"all": "true"}, headers=sup).json()
            assert {r["tenant_id"] for r in rows} == {1, 2}
            assert all(r["tenant_name"] for r in rows)
    finally:
        _cleanup()
