import secrets
from fastapi.testclient import TestClient
from conftest import TEST_PASSWORD
from app.main import app
from app.database import SessionLocal
from app.models.entities import TenantMember
from tools.seed import main as seed


def test_password_scope_and_roles():
    seed()
    with TestClient(app) as c:
        def login(account, password=TEST_PASSWORD):
            r = c.post("/api/auth/login", json=dict(account=account, password=password))
            assert r.status_code == 200
            return {"Authorization": "Bearer " + r.json()["access_token"]}
        owner = login("admin")

        def add(role):
            account = secrets.token_hex(8)
            r = c.post("/api/tenant-users", headers=owner, json=dict(
                account=account, role=role, password=TEST_PASSWORD))
            assert r.status_code == 200, r.text
            return r.json()["id"], account

        aid, a = add("admin")
        eid, e = add("editor")
        admin, editor = login(a), login(e)
        rows = c.get("/api/tenant-users", headers=admin).json()
        assert next(r for r in rows if r["id"] == aid)["is_self"]
        assert next(r for r in rows if r["id"] == eid)["can_reset"]
        uid = next(r["id"] for r in rows if r["role"] == "owner")
        new = secrets.token_urlsafe(12)

        def reset(headers, target, value=new):
            return c.put(f"/api/tenant-users/{target}/password", headers=headers,
                         json=dict(new_password=value)).status_code
        assert reset(admin, aid) == reset(admin, uid) == reset(editor, aid) == 403
        assert reset(login("chenxianggui"), eid) == 404
        assert reset(admin, eid, "short") == 422
        assert c.put(f"/api/tenant-users/{uid}/role", headers=admin, json={"role":"viewer"}).status_code == 403
        assert reset(admin, eid) == 200
        editor = login(e, new)
        with SessionLocal() as db:
            db.add(TenantMember(tenant_id=2, user_id=eid, role="viewer"))
            db.commit()
        assert reset(admin, eid) == 403
        assert not next(r for r in c.get("/api/tenant-users", headers=admin).json() if r["id"] == eid)["can_reset"]
        for headers, account, old in [(admin,a,TEST_PASSWORD),(editor,e,new)]:
            pwd = secrets.token_urlsafe(12)
            assert c.post("/api/auth/password", headers=headers,
                          json=dict(old_password=old,new_password=pwd)).status_code == 200
            login(account, pwd)
