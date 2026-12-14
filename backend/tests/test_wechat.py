"""公众号配置与一键发布：租户隔离、密钥不回显、草稿发布全流程（mock 微信接口）。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.entities import DraftArticle, WechatAccount, WechatPublishLog
from app.services import wechat
from tools.seed import main as seed


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _cleanup() -> None:
    db = SessionLocal()
    try:
        db.query(DraftArticle).delete()
        db.query(WechatPublishLog).delete()
        db.query(WechatAccount).delete()
        db.commit()
    finally:
        db.close()


@pytest.fixture
def client():
    seed()
    _cleanup()
    wechat.clear_token_cache(1)
    wechat.clear_token_cache(2)
    with TestClient(app) as c:
        yield c
    _cleanup()


@pytest.fixture
def mock_wx(monkeypatch):
    calls = {"token": [], "upload": [], "draft": []}

    def fake_token(app_id: str, secret: str) -> str:
        calls["token"].append((app_id, secret))
        return "TEST_TOKEN"

    def fake_upload(token: str, filename: str, image: bytes) -> str:
        calls["upload"].append((token, filename, len(image)))
        return f"MEDIA_{len(calls['upload'])}"

    def fake_draft(token: str, articles: list[dict]) -> str:
        calls["draft"].append((token, articles))
        return f"DRAFT_{len(calls['draft'])}"

    def fake_fetch(source: str) -> tuple[bytes, str]:
        return b"fake-image-bytes", "cover.jpg"

    monkeypatch.setattr(wechat, "wx_get_token", fake_token)
    monkeypatch.setattr(wechat, "wx_upload_image", fake_upload)
    monkeypatch.setattr(wechat, "wx_upload_body_image", lambda *_: "https://mmbiz.qpic.cn/test.jpg")
    monkeypatch.setattr(wechat, "wx_add_draft", fake_draft)
    monkeypatch.setattr(wechat, "fetch_image", fake_fetch)
    return calls


def _add_account(client, headers, name="测试公众号", app_id="wx_test_001", tenant_id=None):
    params = {"tenant_id": tenant_id} if tenant_id else None
    res = client.post("/api/wechat/accounts", headers=headers, params=params, json={
        "name": name, "app_id": app_id, "app_secret": "secret-123", "remark": "测试",
    })
    assert res.status_code == 201, res.text
    return res.json()


def _add_article(client, headers, title="测试文章", html="<p>正文</p>", cover_key=None):
    res = client.post("/api/wechat/articles", headers=headers, json={
        "title": title, "author": "作者", "content_html": html, "cover_key": cover_key,
    })
    assert res.status_code == 201, res.text
    return res.json()


def test_account_crud_isolation_and_secret(client):
    sup = _login(client, "superadmin", TEST_PASSWORD)
    admin = _login(client, "admin", TEST_PASSWORD)
    cxg = _login(client, "chenxianggui", TEST_PASSWORD)
    viewer = _login(client, "viewer", TEST_PASSWORD)

    row = _add_account(client, admin)
    assert row["tenant_id"] == 1
    assert "app_secret" not in row and "app_secret_enc" not in row
    assert row["secret_set"] is True

    # 重名 / 同 AppID 拒绝
    dup = client.post("/api/wechat/accounts", headers=admin, json={
        "name": "测试公众号", "app_id": "another", "app_secret": "x",
    })
    assert dup.status_code == 400

    # 企业隔离：陈香贵看不到陇八味的公众号，也不能改
    assert all(r["tenant_id"] == 2 for r in client.get("/api/wechat/accounts", headers=cxg).json())
    assert client.put(f"/api/wechat/accounts/{row['id']}", headers=cxg, json={"name": "劫持"}).status_code == 404
    assert client.get("/api/wechat/accounts", params={"all": "true"}, headers=admin).status_code == 403

    # viewer 只读
    assert client.post("/api/wechat/accounts", headers=viewer, json={
        "name": "x", "app_id": "x", "app_secret": "x"}).status_code == 403

    # 编辑：密钥留空保留，改名生效
    res = client.put(f"/api/wechat/accounts/{row['id']}", headers=admin, json={
        "name": "陇八味官方", "status": 1,
    })
    assert res.status_code == 200 and res.json()["name"] == "陇八味官方"
    assert res.json()["secret_set"] is True

    # 超管可跨租户为陈香贵建号，且其 owner 可见
    cross = _add_account(client, sup, name="陈香贵主号", app_id="wx_cxg_001", tenant_id=2)
    assert cross["tenant_id"] == 2
    assert any(r["id"] == cross["id"] for r in client.get("/api/wechat/accounts", headers=cxg).json())

    # 软删除
    assert client.delete(f"/api/wechat/accounts/{row['id']}", headers=admin).status_code == 200
    assert all(r["id"] != row["id"] for r in client.get("/api/wechat/accounts", headers=admin).json())


def test_article_crud_and_publish_to_drafts(client, mock_wx):
    admin = _login(client, "admin", TEST_PASSWORD)
    cxg = _login(client, "chenxianggui", TEST_PASSWORD)

    account = _add_account(client, admin)
    # 上传封面（正文无图时也能发）
    upload = client.post("/api/wechat/upload-cover", headers=admin, files={
        "file": ("cover.png", b"\x89PNG\r\n\x1a\n fake", "image/png"),
    })
    assert upload.status_code == 200, upload.text
    cover_key = upload.json()["key"]

    article1 = _add_article(client, admin, "有封面文章", "<p>正文一</p>", cover_key=cover_key)
    article2 = _add_article(client, admin, "正文含图文章", '<p>正文二</p><img src="https://example.com/a.jpg">')
    article3 = _add_article(client, admin, "无封面文章", "<p>正文三</p>")
    assert article1["cover_url"]
    assert article1["tenant_id"] == 1

    # 文章隔离
    assert client.get(f"/api/wechat/articles/{article1['id']}", headers=cxg).status_code == 404

    # 发布：2 个公众号 × 3 篇文章 = 6 条结果，无封面的那篇失败
    account2 = _add_account(client, admin, "第二公众号", "wx_test_002")
    res = client.post("/api/wechat/publish", headers=admin, json={
        "article_ids": [article1["id"], article2["id"], article3["id"]],
        "account_ids": [account["id"], account2["id"]],
    })
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["total"] == 6 and data["succeeded"] == 4 and data["failed"] == 2
    assert len(mock_wx["token"]) == 2  # token 按公众号缓存
    assert len(mock_wx["upload"]) == 4  # 两篇有图的文章 × 两个公众号
    assert "https://mmbiz.qpic.cn/test.jpg" in mock_wx["draft"][0][1][1]["content"]
    assert len(mock_wx["draft"]) == 2  # 每公众号 1 批，每批 2 篇有效文章
    assert all(len(batch) == 2 for _, batch in mock_wx["draft"])
    assert all("script" not in a["content"] for _, batch in mock_wx["draft"] for a in batch)
    assert any(not r["success"] and "封面" in (r["error"] or "") for r in data["results"])

    # 发布状态与发布历史
    rows = {r["id"]: r for r in client.get("/api/wechat/articles", headers=admin).json()}
    assert rows[article1["id"]]["publish_status"] == "published"
    assert rows[article1["id"]]["publish_count"] == 2 and rows[article1["id"]]["published_at"]
    assert rows[article2["id"]]["publish_status"] == "published"
    assert rows[article3["id"]]["publish_status"] == "failed"
    logs = client.get("/api/wechat/publish-logs", headers=admin).json()
    assert len(logs) == 6
    assert sum(1 for log in logs if log["success"]) == 4
    assert len(client.get("/api/wechat/publish-logs", params={"article_id": article1["id"]}, headers=admin).json()) == 2
    assert client.get("/api/wechat/publish-logs", params={"all": "true"}, headers=admin).status_code == 403
    assert len(client.get("/api/wechat/publish-logs", headers=cxg).json()) == 0

    # 待发布文章禁止物理删除；已发布文章可物理删除，但历史保留标题快照
    pending = _add_article(client, admin, "待删除文章", "<p>正文</p>")
    assert client.delete(f"/api/wechat/articles/{pending['id']}?hard=true", headers=admin).status_code == 400
    assert client.delete(f"/api/wechat/articles/{article1['id']}?hard=true", headers=admin).status_code == 200
    assert all(r["id"] != article1["id"] for r in client.get("/api/wechat/articles", headers=admin).json())
    kept_logs = client.get("/api/wechat/publish-logs", headers=admin).json()
    assert len(kept_logs) == 6
    assert any(log["article_id"] is None and log["article_title"] == "有封面文章" for log in kept_logs)

    # 跨租户的文章/公众号不能混着发
    bad = client.post("/api/wechat/publish", headers=admin, json={
        "article_ids": [article2["id"]], "account_ids": [99999],
    })
    assert bad.status_code == 400


def test_html_sanitize_and_token_cache(client, mock_wx):
    from app.services import wechat as wx

    html = '<p>安全内容</p><script>alert(1)</script><img src="x" onerror="alert(2)">'
    cleaned = wx.sanitize_html(html)
    assert "alert(1)" not in cleaned and "onerror" not in cleaned
    assert wx.extract_first_image('<img src="https://a.com/b.png" />') == "https://a.com/b.png"

    admin = _login(client, "admin", TEST_PASSWORD)
    account = _add_account(client, admin, "缓存测试号", "wx_cache_001")
    article = _add_article(client, admin, "缓存文章", '<img src="https://a.com/b.png"><p>正文</p>')
    for _ in range(2):
        res = client.post("/api/wechat/publish", headers=admin, json={
            "article_ids": [article["id"]], "account_ids": [account["id"]],
        })
        assert res.status_code == 200 and res.json()["succeeded"] == 1
    assert len(mock_wx["token"]) == 1  # 第二次命中缓存，不重复换 token

    # 改密钥后缓存失效
    client.put(f"/api/wechat/accounts/{account['id']}", headers=admin, json={"app_secret": "new-secret"})
    client.post("/api/wechat/publish", headers=admin, json={
        "article_ids": [article["id"]], "account_ids": [account["id"]],
    })
    assert len(mock_wx["token"]) == 2


def test_wechat_check_does_not_send(client, mock_wx):
    auth = _login(client, "admin", TEST_PASSWORD)
    account = _add_account(client, auth, "公众号检查", "wx_check")
    res = client.post(f"/api/wechat/accounts/{account['id']}/check", headers=auth)
    assert res.json() == {"valid": True}
    assert len(mock_wx["token"]) == 1 and not mock_wx["draft"] and not mock_wx["upload"]


@pytest.mark.parametrize("code,hint", [
    (40013, "AppID"), (40125, "AppSecret"), (40001, "AppSecret"),
    (40164, "203.0.113.10"), (89503, "管理员"), (45009, "次数"), (98765, "98765"),
])
def test_wechat_diagnostics_do_not_echo_secrets(client, monkeypatch, code, hint):
    import httpx
    auth = _login(client, "admin", TEST_PASSWORD)
    account = _add_account(client, auth, "公众号检查", "wx_test")
    def rejected(*args, **kwargs):
        return httpx.Response(200, json={
            "errcode": code, "errmsg": "invalid ip 203.0.113.10 ipv6 ::ffff:203.0.113.10 secret-123",
        })
    monkeypatch.setattr(wechat.httpx, "get", rejected)
    res = client.post(f"/api/wechat/accounts/{account['id']}/check", headers=auth)
    assert res.status_code == 400
    assert str(code) in res.text and hint in res.text
    assert "secret-123" not in res.text and "invalid ip" not in res.text


def test_wechat_connection_failures(monkeypatch):
    import httpx
    for error, hint in [(ImportError("socksio"), "socksio"),
                        (httpx.ReadTimeout("secret-123"), "超时"),
                        (httpx.ProxyError("secret-123"), "代理"),
                        (httpx.ConnectError("secret-123"), "无法连接")]:
        def fail(*args, **kwargs):
            raise error
        monkeypatch.setattr(wechat.httpx, "get", fail)
        with pytest.raises(wechat.WechatConnectionError, match=hint) as exc:
            wechat.wx_get_token("app", "secret-123")
        assert "secret-123" not in str(exc.value)
