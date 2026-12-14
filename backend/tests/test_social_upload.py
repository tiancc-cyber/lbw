"""抖音图文发布：多租户权限、cookie 不回显、子进程调用与发布历史（mock sau CLI）。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

import json
import threading
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models.entities import DistributeItem, SocialAccount, SocialPublishLog
from app.services import social_upload
from tools.seed import main as seed

COOKIE = json.dumps({"cookies": [{"name": "sessionid", "value": "test-session"}], "origins": []})


def _login(client: TestClient, account: str, password: str) -> dict:
    res = client.post("/api/auth/login", json={"account": account, "password": password})
    assert res.status_code == 200, res.text
    return {"Authorization": f"Bearer {res.json()['access_token']}"}


def _cleanup() -> None:
    db = SessionLocal()
    try:
        db.query(SocialPublishLog).delete()
        db.query(SocialAccount).delete()
        db.query(DistributeItem).delete()
        db.commit()
    finally:
        db.close()


@pytest.fixture
def client(tmp_path, monkeypatch):
    seed()
    _cleanup()
    monkeypatch.setattr(social_upload, "tool_root", lambda: tmp_path)
    monkeypatch.setattr(social_upload, "_login_sessions", {})
    with TestClient(app) as c:
        yield c
    _cleanup()


@pytest.fixture
def mock_sau(monkeypatch):
    calls: list[list[str]] = []

    def fake_run(cmd: list[str], cwd, timeout: int) -> dict:
        calls.append(cmd)
        return {"returncode": 0, "stdout": "valid" if "check" in cmd else "Douyin note upload submitted: 1 images", "stderr": ""}

    monkeypatch.setattr(social_upload, "run_command", fake_run)
    return calls


def _add_account(client: TestClient, headers: dict, name="测试抖音号", key="tester", tenant_id=None):
    params = {"tenant_id": tenant_id} if tenant_id else None
    res = client.post("/api/social/accounts", headers=headers, params=params, json={
        "name": name, "account_key": key, "cookie_json": COOKIE,
    })
    assert res.status_code == 201, res.text
    return res.json()


def _upload_image(client: TestClient, headers: dict) -> str:
    res = client.post("/api/social/upload-image", headers=headers, files={
        "file": ("a.png", b"\x89PNG\r\n\x1a\n fake", "image/png"),
    })
    assert res.status_code == 200, res.text
    return res.json()["key"]


def test_accounts_are_tenant_scoped_and_cookie_never_echoed(client):
    sup = _login(client, "superadmin", TEST_PASSWORD)
    admin = _login(client, "admin", TEST_PASSWORD)

    assert client.get("/api/social/accounts", headers=sup).status_code == 200
    assert client.get("/api/social/accounts", headers=admin).status_code == 200
    assert client.get("/api/social/accounts?all=true", headers=admin).status_code == 403
    assert client.post("/api/social/accounts?tenant_id=2", headers=admin, json={
        "name": "x", "account_key": "x", "cookie_json": COOKIE,
    }).status_code == 403

    row = _add_account(client, sup)
    assert row["tenant_id"] == 1
    assert row["cookie_set"] is True
    assert row["account_key"].startswith("t1_dy_")
    assert row["account_key"] != "t1_tester"  # 用户传的标识被忽略，服务端自动生成
    assert "cookie_json" not in row and "cookie_enc" not in row

    cross = _add_account(client, sup, name="陈香贵抖音", key="cxg", tenant_id=2)
    assert cross["tenant_id"] == 2
    rows = client.get("/api/social/accounts", headers=sup, params={"tenant_id": 2}).json()
    assert [r["id"] for r in rows] == [cross["id"]]

    updated = client.put(f"/api/social/accounts/{row['id']}", headers=sup, json={"name": "改名"})
    assert updated.status_code == 200 and updated.json()["name"] == "改名"
    assert client.delete(f"/api/social/accounts/{row['id']}", headers=sup).status_code == 200


def test_check_and_publish_note(client, mock_sau):
    sup = _login(client, "superadmin", TEST_PASSWORD)
    account = _add_account(client, sup)

    checked = client.post(f"/api/social/accounts/{account['id']}/check", headers=sup)
    assert checked.status_code == 200 and checked.json()["valid"] is True
    assert client.get("/api/social/accounts", headers=sup).json()[0]["cookie_status"] == "valid"

    image_key = _upload_image(client, sup)
    res = client.post("/api/social/publish", headers=sup, json={
        "account_id": account["id"],
        "title": "抖音图文测试",
        "note": "正文内容",
        "image_keys": [image_key],
        "tags": ["测试", "美食"],
    })
    assert res.status_code == 200, res.text
    assert res.json()["success"] is True

    publish_cmd = [cmd for cmd in mock_sau if "upload-note" in cmd][0]
    assert "--account" in publish_cmd and account["account_key"] in publish_cmd
    assert "--title" in publish_cmd and "抖音图文测试" in publish_cmd
    assert "--note" in publish_cmd and "正文内容" in publish_cmd
    assert "--headed" in publish_cmd  # 发布默认有头，和扫码登录一致
    assert "--tags" in publish_cmd and "测试,美食" in publish_cmd
    assert not social_upload.cookie_file(account["account_key"]).exists()

    logs = client.get("/api/social/publish-logs", headers=sup).json()
    assert len(logs) == 1 and logs[0]["success"] == 1 and logs[0]["image_count"] == 1


def test_publish_with_schedule(client, mock_sau):
    """定时发布：合法时间透传 --schedule；过期/不足 2 小时被拦截。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    account = _add_account(client, sup)
    image_key = _upload_image(client, sup)
    schedule = (datetime.now() + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")

    res = client.post("/api/social/publish", headers=sup, json={
        "account_id": account["id"], "title": "定时图文",
        "image_keys": [image_key], "publish_at": schedule,
    })
    assert res.status_code == 200, res.text
    assert res.json()["success"] is True and res.json()["publish_at"] == schedule
    publish_cmd = [cmd for cmd in mock_sau if "upload-note" in cmd][0]
    assert "--schedule" in publish_cmd and schedule in publish_cmd

    bad = client.post("/api/social/publish", headers=sup, json={
        "account_id": account["id"], "title": "定时图文",
        "image_keys": [image_key], "publish_at": "2020-01-01 10:00",
    })
    assert bad.status_code == 400 and "2 小时" in bad.json()["detail"]


def test_publish_rejects_too_many_images_and_title(client, mock_sau):
    sup = _login(client, "superadmin", TEST_PASSWORD)
    account = _add_account(client, sup)
    image_key = _upload_image(client, sup)

    too_many = client.post("/api/social/publish", headers=sup, json={
        "account_id": account["id"], "title": "标题",
        "image_keys": [image_key] * 36,
    })
    assert too_many.status_code in (400, 422)

    too_long = client.post("/api/social/publish", headers=sup, json={
        "account_id": account["id"], "title": "这个标题明显超过了抖音图文二十个字的上限呀",
        "image_keys": [image_key],
    })
    assert too_long.status_code in (400, 422)
    assert client.get("/api/social/publish-logs", headers=sup).json() == []


def test_qrcode_login_flow(client, monkeypatch, tmp_path):
    """扫码登录：可先建空号；二维码以 data URL 下发但不含 cookie；成功后加密入库。"""
    from app.database import SessionLocal as _DB

    sup = _login(client, "superadmin", TEST_PASSWORD)

    # 先建一个没有 cookie 的账号
    res = client.post("/api/social/accounts", headers=sup, json={
        "name": "扫码号", "account_key": "scan01", "cookie_json": "",
    })
    assert res.status_code == 201, res.text
    account = res.json()
    assert account["cookie_set"] is False
    assert account["account_key"].startswith("t1_dy_")

    # 伪造登录脚本：写一个二维码 PNG，结束后写 cookie 文件
    def fake_login(cmd, cwd, timeout, **kwargs):
        joined = " ".join(str(part) for part in cmd)
        assert "douyin_login.py" in joined and account["account_key"] in joined
        assert kwargs["account_id"] == account["id"] and kwargs["generation"] >= 1
        cookies = tmp_path / "cookies"
        cookies.mkdir(exist_ok=True)
        qr = cookies / f"douyin_{account['account_key']}_login_qrcode_20260101_000000.png"
        qr.write_bytes(b"\x89PNG\r\n\x1a\n fake")
        (cookies / f"douyin_{account['account_key']}.json").write_text(COOKIE, encoding="utf-8")
        return {"returncode": 0, "stdout": "login flow completed", "stderr": ""}

    # 直接同步调用 worker 逻辑，避免测试里等线程
    monkeypatch.setattr(social_upload, "run_login_command", fake_login)
    social_upload._login_worker(account["id"], account["account_key"])

    status = client.get(f"/api/social/accounts/{account['id']}/login-status", headers=sup)
    assert status.status_code == 200, status.text
    assert status.json()["status"] == "success"
    assert "cookie" not in json.dumps(status.json()).lower()

    db = _DB()
    try:
        row = db.get(SocialAccount, account["id"])
        assert row.cookie_enc and row.cookie_status == "valid" and row.last_login_at
    finally:
        db.close()

    rows = client.get("/api/social/accounts", headers=sup).json()
    target = [r for r in rows if r["id"] == account["id"]][0]
    assert target["cookie_set"] is True
    assert not social_upload.cookie_file(account["account_key"]).exists()


def test_login_status_and_force_refresh(client, monkeypatch, tmp_path):
    """扫码状态暴露二维码时间；force 刷新会递增 generation 并返回专用提示。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    res = client.post("/api/social/accounts", headers=sup, json={
        "name": "刷新二维码测试号", "cookie_json": "",
    })
    assert res.status_code == 201, res.text
    account_id = res.json()["id"]
    account_key = res.json()["account_key"]

    gate = threading.Event()

    def fake_login(cmd, cwd, timeout, **kwargs):
        gate.wait(timeout=2)
        return {"returncode": 0, "stdout": "", "stderr": ""}

    monkeypatch.setattr(social_upload, "run_login_command", fake_login)

    first = client.post(f"/api/social/accounts/{account_id}/login", headers=sup)
    assert first.status_code == 200 and first.json()["status"] == "running"

    # 手工放一张二维码，验证状态接口把生成时间和提示带出来
    cookies = tmp_path / "cookies"
    cookies.mkdir(exist_ok=True)
    (cookies / f"douyin_{account_key}_login_qrcode_20260101_000000.png").write_bytes(b"\x89PNG\r\n\x1a\n fake")
    response = client.get(f"/api/social/accounts/{account_id}/login-status", headers=sup)
    assert "no-store" in response.headers["Cache-Control"]
    status = response.json()
    assert status["status"] == "running"
    assert status["qrcode"].startswith("data:image/png;base64,")
    assert status["qrcode_at"] and "二维码" in status["message"]

    refreshed = client.post(
        f"/api/social/accounts/{account_id}/login?force=true", headers=sup
    )
    assert refreshed.status_code == 200
    assert refreshed.json()["message"] == "已重新生成二维码，请等待页面更新"
    assert social_upload._login_sessions[account_id]["generation"] >= 2
    gate.set()


def test_distribute_to_multiple_platforms(client, monkeypatch):
    """一键分发：一份内容同时投递公众号与抖音，逐账号汇总结果。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    import uuid as _uuid
    _unique = _uuid.uuid4().hex[:10]
    wx = client.post("/api/wechat/accounts", headers=sup, json={
        "name": f"分发专用{_unique}", "app_id": f"wx-dist-{_unique}", "app_secret": "secret-a",
    })
    assert wx.status_code == 201, wx.text
    wx_id = wx.json()["id"]
    dy = _add_account(client, sup, name="分发抖音号", key="dist01")

    calls = []

    def fake_wx(account, articles):
        calls.append(("wechat", account.id))
        return [{"article_id": articles[0].id, "article_title": articles[0].title,
                 "account_id": account.id, "account_name": account.name,
                 "success": True, "error": None, "draft_media_id": "media-1"}]

    def fake_dy(account, title, note, image_keys, tags, publish_at=None):
        calls.append(("douyin", account.id))
        assert title == "分发测试标题" and len(title) <= 20
        assert "<" not in note  # HTML 已转纯文本
        return {"success": True, "error": None, "cookie_text": None}

    monkeypatch.setattr("app.services.wechat.publish_to_account", fake_wx)
    monkeypatch.setattr(social_upload, "publish_note", fake_dy)

    res = client.post("/api/distribute", headers=sup, json={
        "title": "分发测试标题",
        "body_html": "<p>正文一</p><p>正文二</p>",
        "image_keys": [_upload_image(client, sup)],
        "tags": ["测试"],
        "wechat_account_ids": [wx_id],
        "douyin_account_ids": [dy["id"]],
    })
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["total"] == 2 and data["succeeded"] == 2, data
    assert {c[0] for c in calls} == {"wechat", "douyin"}
    assert len(client.get("/api/wechat/publish-logs", headers=sup).json()) >= 1
    assert len(client.get("/api/social/publish-logs", headers=sup).json()) >= 1


def test_distribute_rejects_unknown_account_for_tenant(client):
    admin = _login(client, "admin", TEST_PASSWORD)
    res = client.post("/api/distribute", headers=admin, json={
        "title": "标题", "body_html": "<p>正文</p>",
        "douyin_account_ids": [999999],
    })
    assert res.status_code == 400 and "目标账号" in res.json()["detail"]


def test_distribute_items_crud_and_batch(client, monkeypatch):
    """内容表格：先建多条内容（可无平台），后选平台，一键发布只发已选平台的，未选的跳过。"""
    from app.models.entities import DistributeItem as Item

    db = SessionLocal()
    try:
        db.query(Item).delete()
        db.commit()
    finally:
        db.close()

    sup = _login(client, "superadmin", TEST_PASSWORD)
    img = _upload_image(client, sup)
    dy = _add_account(client, sup, name="批量抖音号", key="batch01")
    import uuid as _uuid
    _u = _uuid.uuid4().hex[:10]
    wx = client.post("/api/wechat/accounts", headers=sup, json={
        "name": f"批量公众号{_u}", "app_id": f"wx-batch-{_u}", "app_secret": "s",
    })
    assert wx.status_code == 201, wx.text
    wx_id = wx.json()["id"]

    schedule = (datetime.now() + timedelta(hours=3)).strftime("%Y-%m-%d %H:%M")
    # 两条内容：A 选了双平台且抖音定时，B 不选平台
    a = client.post("/api/distribute/items", headers=sup, json={
        "title": "内容A", "body_html": "<p>正文A</p>",
        "image_keys": [img],
        "targets": [
            {"platform": "wechat", "account_id": wx_id},
            {"platform": "douyin", "account_id": dy["id"], "publish_at": schedule},
        ],
    })
    assert a.status_code == 201, a.text
    b = client.post("/api/distribute/items", headers=sup, json={
        "title": "内容B", "body_html": "<p>正文B</p>",
    })
    assert b.status_code == 201, b.text
    a_id, b_id = a.json()["id"], b.json()["id"]

    # 后选平台：B 没图片却选抖音 → 被规则拦截
    bad = client.patch(f"/api/distribute/items/{b_id}", headers=sup, json={
        "targets": [{"platform": "douyin", "account_id": dy["id"]}],
    })
    assert bad.status_code == 400 and "图片" in bad.json()["detail"]

    # 定时时间过期 → 被规则拦截
    bad_time = client.patch(f"/api/distribute/items/{a_id}", headers=sup, json={
        "targets": [{"platform": "douyin", "account_id": dy["id"], "publish_at": "2020-01-01 10:00"}],
    })
    assert bad_time.status_code == 400 and "2 小时" in bad_time.json()["detail"]

    # 给 B 补上图片后再选抖音 → 成功
    patch = client.patch(f"/api/distribute/items/{b_id}", headers=sup, json={
        "image_keys": [img],
        "targets": [{"platform": "douyin", "account_id": dy["id"]}],
    })
    assert patch.status_code == 200, patch.text
    assert patch.json()["targets"][0]["platform"] == "douyin"

    # 标题超 20 字 + 抖音 → 被拦截
    long_title = client.patch(f"/api/distribute/items/{b_id}", headers=sup, json={
        "title": "这是一个超过二十个字的超长标题用来验证抖音标题限制是否生效啊啊啊",
    })
    assert long_title.status_code == 400 and "20" in long_title.json()["detail"]

    # Markdown 正文存储与回读
    md = client.post("/api/distribute/items", headers=sup, json={
        "title": "MD内容", "body_html": "# 标题\n\n**加粗**", "body_format": "md",
    })
    assert md.status_code == 201 and md.json()["body_format"] == "md"

    calls = []

    def fake_wx(account, articles):
        calls.append(("wechat", account.id))
        return [{"success": True, "error": None, "draft_media_id": "m"}]

    def fake_dy(account, title, note, image_keys, tags, publish_at=None):
        calls.append(("douyin", account.id, publish_at))
        return {"success": True, "error": None, "cookie_text": None}

    monkeypatch.setattr("app.services.wechat.publish_to_account", fake_wx)
    monkeypatch.setattr(social_upload, "publish_note", fake_dy)

    # 只发 A：B 后选的平台也在库里，但不选就不发
    res = client.post("/api/distribute/run", headers=sup, json=[a_id])
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["total"] == 2 and data["succeeded"] == 2 and data["skipped"] == 0
    assert {c[0] for c in calls} == {"wechat", "douyin"}
    dy_calls = [c for c in calls if c[0] == "douyin"]
    assert len(dy_calls) == 1 and dy_calls[0][2] == schedule
    assert any(r.get("publish_at") == schedule for r in data["results"])

    db = SessionLocal()
    try:
        assert db.get(Item, a_id).status == "published"
        assert db.get(Item, b_id).status == "draft"
    finally:
        db.close()

    # 删除 B
    assert client.delete(f"/api/distribute/items/{b_id}", headers=sup).status_code == 204
    rows = client.get("/api/distribute/items", headers=sup).json()
    assert b_id not in [r["id"] for r in rows]


def test_distribute_failure_reason_is_returned_and_persisted(client, monkeypatch):
    """失败原因必须随分发结果返回、写入 last_result，并落进各平台发布历史。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    img = _upload_image(client, sup)
    dy = _add_account(client, sup, name="失败抖音号", key="fail01")
    import uuid as _uuid
    _u = _uuid.uuid4().hex[:10]
    wx = client.post("/api/wechat/accounts", headers=sup, json={
        "name": f"失败公众号{_u}", "app_id": f"wx-fail-{_u}", "app_secret": "s",
    })
    assert wx.status_code == 201, wx.text

    created = client.post("/api/distribute/items", headers=sup, json={
        "title": "失败原因测试",
        "body_html": "<p>验证失败原因展示</p>",
        "image_keys": [img],
        "targets": [
            {"platform": "wechat", "account_id": wx.json()["id"]},
            {"platform": "douyin", "account_id": dy["id"]},
        ],
    })
    assert created.status_code == 201, created.text
    item_id = created.json()["id"]

    wx_error = "微信 errcode=40013: invalid appid"
    dy_error = "登录态失效，请重新扫码"
    monkeypatch.setattr(
        "app.services.wechat.publish_to_account",
        lambda account, articles: [{"success": False, "error": wx_error, "draft_media_id": ""}],
    )
    monkeypatch.setattr(
        social_upload, "publish_note",
        lambda account, title, note, image_keys, tags, publish_at=None: {
            "success": False, "error": dy_error, "cookie_text": None,
        },
    )

    res = client.post("/api/distribute/run", headers=sup, json=[item_id])
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["succeeded"] == 0
    assert {r["error"] for r in data["results"]} == {wx_error, dy_error}

    row = next(r for r in client.get("/api/distribute/items", headers=sup).json() if r["id"] == item_id)
    assert row["status"] == "failed"
    assert {r["error"] for r in row["last_result"]} == {wx_error, dy_error}

    assert any(log["error"] == wx_error for log in client.get("/api/wechat/publish-logs", headers=sup).json())
    assert any(log["error"] == dy_error for log in client.get("/api/social/publish-logs", headers=sup).json())


def test_error_from_keeps_stdout_and_stderr():
    """CLI 两个输出流都要保留，避免真实原因被空 stderr 或泛化提示盖掉。"""
    text = social_upload._error_from({
        "returncode": 1, "stdout": "stdout detail", "stderr": "stderr detail",
    })
    assert "stderr detail" in text and "stdout detail" in text


def test_distribute_preview_and_cover(client):
    """预览返回渲染后的 HTML（非源码）；封面 key 存取并回显 url。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)

    pv = client.post("/api/distribute/preview", headers=sup, json={
        "body_html": "# 标题\n\n**加粗**", "body_format": "md",
    })
    assert pv.status_code == 200, pv.text
    html = pv.json()["html"]
    assert "<h1>标题</h1>" in html and "<strong>加粗</strong>" in html
    assert "# 标题" not in html  # 不是源码

    cover = client.post("/api/wechat/upload-cover", headers=sup, files={
        "file": ("cover.png", b"\x89PNG\r\n\x1a\n fake", "image/png"),
    })
    assert cover.status_code == 200, cover.text
    key = cover.json()["key"]

    item = client.post("/api/distribute/items", headers=sup, json={
        "title": "封面测试", "body_html": "<p>正文</p>", "body_format": "html",
        "cover_key": key,
    })
    assert item.status_code == 201, item.text
    assert item.json()["cover_key"] == key and item.json()["cover_url"]

    rows = client.get("/api/distribute/items", headers=sup).json()
    target = [r for r in rows if r["id"] == item.json()["id"]][0]
    assert target["cover_key"] == key
    client.delete(f"/api/distribute/items/{item.json()['id']}", headers=sup)


# ===== 多平台账号配置 =====
def test_multi_platform_accounts_and_cookie_paths(client, mock_sau):
    """不同平台账号各自生成独立 account_key、独立 cookie 文件，并可平台过滤。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)

    # 抖音仍用 sessionid cookie；其他平台只要求 cookies 数组非空即可
    xhs_cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    res = client.post("/api/social/accounts", headers=sup, json={
        "name": "小红书号", "platform": "xiaohongshu", "cookie_json": xhs_cookie,
    })
    assert res.status_code == 201, res.text
    xhs = res.json()
    assert xhs["platform"] == "xiaohongshu"
    assert xhs["account_key"].startswith("t1_xhs_"), xhs["account_key"]

    # 非法的 sessionid 校验只针对抖音，不应拦截小红书
    no_session = json.dumps({"cookies": [{"name": "web_session", "value": "x"}], "origins": []})
    res2 = client.post("/api/social/accounts", headers=sup, json={
        "name": "快手号", "platform": "kuaishou", "cookie_json": no_session,
    })
    assert res2.status_code == 201, res2.text
    assert res2.json()["account_key"].startswith("t1_ks_")

    # 未知平台被拒绝
    bad = client.post("/api/social/accounts", headers=sup, json={
        "name": "x", "platform": "unknown_platform", "cookie_json": xhs_cookie,
    })
    assert bad.status_code == 400, bad.text

    # 平台过滤
    all_rows = client.get("/api/social/accounts", headers=sup).json()
    xhs_rows = client.get("/api/social/accounts", headers=sup, params={"platform": "xiaohongshu"}).json()
    assert any(r["id"] == xhs["id"] for r in all_rows)
    assert all(r["platform"] == "xiaohongshu" for r in xhs_rows)
    assert any(r["id"] == xhs["id"] for r in xhs_rows)
    assert not any(r["platform"] == "kuaishou" for r in xhs_rows)

    # cookie 文件路径按平台 CLI 名隔离
    root = social_upload.tool_root()
    assert (root / "cookies" / f"xiaohongshu_{xhs['account_key']}.json").exists() is False  # 建号已清理明文
    path = social_upload.cookie_file(xhs["account_key"], "xiaohongshu")
    assert path.name == f"xiaohongshu_{xhs['account_key']}.json"
    assert social_upload.cookie_file(xhs["account_key"], "douyin").name == f"douyin_{xhs['account_key']}.json"


def test_check_uses_platform_cli(client, mock_sau):
    """检查登录态时按账号平台调用对应 sau CLI 子命令。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    xhs_cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    row = client.post("/api/social/accounts", headers=sup, json={
        "name": "小红书检查", "platform": "xiaohongshu", "cookie_json": xhs_cookie,
    }).json()
    res = client.post(f"/api/social/accounts/{row['id']}/check", headers=sup)
    assert res.status_code == 200, res.text
    assert res.json()["valid"] is True
    cmd = mock_sau[-1]
    assert cmd[1] == "xiaohongshu" and "check" in cmd, cmd


def test_video_platform_publish_returns_clear_error(client):
    """视频平台只做配置入口，图文发布给出明确提示而非静默失败。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    wb_cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    row = client.post("/api/social/accounts", headers=sup, json={
        "name": "微博号", "platform": "weibo", "cookie_json": wb_cookie,
    }).json()
    image = _upload_image(client, sup)
    res = client.post("/api/social/publish", headers=sup, json={
        "account_id": row["id"], "title": "测试", "note": "正文",
        "image_keys": [image], "tags": [],
    })
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["success"] is False
    assert "视频" in body["error"], body


# ===== 各平台登录方式差异 =====
def test_login_command_headed_compat():
    """知乎/雪球/B站的 login 不接受 --headed，其余扫码平台需要带。"""
    # 账密 / 终端类：不能追加 --headed
    for platform in ("zhihu", "xueqiu", "bilibili"):
        cmd = social_upload._login_command("t1_test123", platform)
        assert "--headed" not in cmd and "--headless" not in cmd, (platform, cmd)
        assert "login" in cmd and "t1_test123" in cmd
    # 扫码类：默认有头
    for platform in ("xiaohongshu", "kuaishou", "tencent", "weibo"):
        cmd = social_upload._login_command("t1_test123", platform)
        assert "--headed" in cmd, (platform, cmd)


def test_login_status_login_kind(client, monkeypatch):
    """账密类返回 login_kind=manual 且无二维码，扫码类返回 qrcode。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    zh_cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    zh = client.post("/api/social/accounts", headers=sup, json={
        "name": "知乎账密号", "platform": "zhihu", "cookie_json": zh_cookie,
    }).json()

    # 模拟一个 running 的登录会话（账密类登录由 sau 在可见 Chrome 里完成，不落二维码）
    with social_upload._login_lock:
        social_upload._login_sessions[zh["id"]] = {"status": "running", "cookie_text": None}
    st = social_upload.login_status(zh["id"], zh["account_key"], "zhihu")
    assert st["login_kind"] == "manual", st
    assert st.get("qrcode") is None
    assert "Chrome" in st["message"], st

    xhs_cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    xhs = client.post("/api/social/accounts", headers=sup, json={
        "name": "小红书扫码号", "platform": "xiaohongshu", "cookie_json": xhs_cookie,
    }).json()
    with social_upload._login_lock:
        social_upload._login_sessions[xhs["id"]] = {"status": "running", "cookie_text": None}
    st2 = social_upload.login_status(xhs["id"], xhs["account_key"], "xiaohongshu")
    assert st2["login_kind"] == "qrcode", st2


# ===== 分发多平台扩展 =====
def test_distribute_targets_accept_new_platforms(client, mock_sau):
    """分发 targets 接受小红书/快手/视频号等平台；视频平台创建允许、发布返回明确提示。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    xhs_cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    xhs = client.post("/api/social/accounts", headers=sup, json={
        "name": "小红书分发号", "platform": "xiaohongshu", "cookie_json": xhs_cookie,
    }).json()
    tencent = client.post("/api/social/accounts", headers=sup, json={
        "name": "视频号占位号", "platform": "tencent", "cookie_json": xhs_cookie,
    }).json()
    image = _upload_image(client, sup)
    # 小红书 + 视频号一起选，创建成功
    res = client.post("/api/distribute/items", headers=sup, json={
        "title": "多平台测试", "body_html": "<p>正文</p>", "body_format": "html",
        "image_keys": [image], "tags": [],
        "targets": [
            {"platform": "xiaohongshu", "account_id": xhs["id"]},
            {"platform": "tencent", "account_id": tencent["id"]},
        ],
    })
    assert res.status_code == 201, res.text

    # 发布：小红书走 mock CLI；视频号返回明确"需视频素材"提示
    res2 = client.post("/api/distribute/run?tenant_id=1", headers=sup, json=[
        json.loads(res.text)["id"]
    ])
    assert res2.status_code == 200, res2.text
    body = res2.json()
    by_platform = {r["platform"]: r for r in body["results"]}
    assert "tencent" in by_platform
    assert by_platform["tencent"]["success"] is False
    assert "视频" in by_platform["tencent"]["error"], by_platform["tencent"]
    assert "xiaohongshu" in by_platform  # 走 publish_note（mock 环境成功或失败均有结果）


def test_distribute_rejects_unknown_platform(client):
    """未知平台在创建时被拒绝。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    res = client.post("/api/distribute/items", headers=sup, json={
        "title": "x", "body_html": "<p>x</p>", "image_keys": [], "tags": [],
        "targets": [{"platform": "no_such_platform", "account_id": 1}],
    })
    assert res.status_code == 400, res.text
    assert "不支持的平台" in res.text


def test_social_account_extra_fields(client):
    """雪球/大鱼号支持期望昵称扩展字段；其他平台的 extra 被白名单过滤。"""
    sup = _login(client, "superadmin", TEST_PASSWORD)
    cookie = json.dumps({"cookies": [{"name": "a1", "value": "x"}], "origins": []})
    res = client.post("/api/social/accounts", headers=sup, json={
        "name": "雪球期望昵称", "platform": "xueqiu", "cookie_json": cookie,
        "extra": {"expected_name": "测试昵称", "hack_field": "x"},
    })
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["extra_json"] == {"expected_name": "测试昵称"}, body

    # 抖音不在此白名单 → extra 被清空
    dy = client.post("/api/social/accounts", headers=sup, json={
        "name": "抖音 extra", "platform": "douyin", "cookie_json": json.dumps({
            "cookies": [{"name": "sessionid", "value": "x"}], "origins": [],
        }),
        "extra": {"expected_name": "x"},
    })
    assert dy.status_code == 201, dy.text
    assert dy.json()["extra_json"] is None

    # 登录命令带期望昵称
    cmd = social_upload._login_command(body["account_key"], "xueqiu", {"expected_name": "测试昵称"})
    assert "--expected-name" in cmd and "测试昵称" in cmd


def _social(client, auth, platform, tenant_id=1):
    result = client.post("/api/social/accounts", headers=auth, params={"tenant_id": tenant_id}, json={
        "name": platform, "platform": platform,
        "cookie_json": json.dumps({"cookies": [{"name": "sessionid" if platform == "douyin" else "a1", "value": "test"}]}),
    })
    assert result.status_code == 201, result.text
    return result.json()


def test_non_douyin_login_check_update_deleted_scope(client, mock_sau, monkeypatch):
    auth = _login(client, "superadmin", TEST_PASSWORD)
    a = _social(client, auth, "xiaohongshu", 2)
    path = f"/api/social/accounts/{a['id']}"
    assert client.post(path + "/check", headers=auth).status_code == 404
    assert client.post(path + "/check?tenant_id=2", headers=auth).json() == {"valid": True, "error": None}
    assert not social_upload.cookie_file(a["account_key"], a["platform"]).exists()
    cookie = json.dumps({"cookies": [{"name": "web_session", "value": "demo"}]})
    assert client.put(path + "?tenant_id=2", headers=auth, json={"cookie_json": cookie}).status_code == 200
    assert client.put(path + "?tenant_id=2", headers=auth, json={"cookie_json": "{}"}).status_code == 400
    monkeypatch.setattr(social_upload, "run_command", lambda *a, **k: {"returncode": 0, "stdout": "invalid", "stderr": ""})
    assert client.post(path + "/check?tenant_id=2", headers=auth).json()["valid"] is False
    assert client.delete(path + "?tenant_id=2", headers=auth).status_code == 200
    assert client.get("/api/social/accounts?all=true", headers=auth).json() == []


def test_async_delivery_and_retry_skips_success(client, monkeypatch):
    auth = _login(client, "superadmin", TEST_PASSWORD)
    accounts = [_social(client, auth, p) for p in ("xiaohongshu", "kuaishou")]
    schedule = (datetime.now() + timedelta(days=1)).strftime("%Y-%m-%d %H:%M")
    targets = [{"platform": a["platform"], "account_id": a["id"], "publish_at": schedule} for a in accounts]
    created = client.post("/api/distribute/items", headers=auth, json={
        "title": "一图多发", "body_html": "正文", "tags": [str(i) for i in range(10)],
        "image_keys": [_upload_image(client, auth)], "targets": targets,
    })
    assert created.status_code == 201, created.text
    ids = [created.json()["id"]]
    calls = []

    def send(account, title, note, keys, tags, publish_at=None):
        calls.append(account.platform)
        assert publish_at == schedule and len(tags) == 10
        return {"success": account.platform != "kuaishou" or calls.count("kuaishou") > 1, "error": None}

    monkeypatch.setattr(social_upload, "publish_note", send)
    admin = _login(client, "admin", TEST_PASSWORD)
    other = _login(client, "chenxianggui", TEST_PASSWORD)
    assert client.post("/api/distribute/run", headers=other, json=ids).status_code == 400
    for expected in ("partial", "published"):
        response = client.post("/api/distribute/run?background=true", headers=admin, json=ids)
        assert response.status_code in (200, 202), response.text
        row = client.get("/api/distribute/items", headers=auth).json()[0]
        assert row["status"] == expected and len(row["last_result"]) == 2, row
        if expected == "partial":
            assert row["last_result"][1]["error"]
    assert sorted(calls[:2]) == ["kuaishou", "xiaohongshu"] and calls[2:] == ["kuaishou"]
    assert client.post("/api/distribute/run", headers=auth, json=ids).status_code == 409
    changed = client.patch(f"/api/distribute/items/{ids[0]}", headers=auth, json={"body_html": "新版本"})
    assert changed.json()["status"] == "draft" and not changed.json()["last_result"]


def test_article_video_submission(client, monkeypatch):
    from pathlib import Path
    from app.services.distribution_media import ARTICLES, VIDEOS

    auth = _login(client, "superadmin", TEST_PASSWORD)
    image = _upload_image(client, auth)
    video = client.post("/api/social/upload-video", headers=auth, files={
        "file": ("video.mp4", b"0000ftypisom" + b"0" * 256, "video/mp4")
    }).json()["key"]
    targets = []
    for platform in sorted(ARTICLES | VIDEOS):
        a = _social(client, auth, platform)
        target = {"platform": platform, "account_id": a["id"], "mode": "article" if platform in ARTICLES else "video"}
        if platform == "xueqiu":
            target["declaration"] = "本文包含AI生成内容"
        if platform == "dayu":
            target.update(declaration="转载", source_url="https://example.com/source")
        if platform in VIDEOS:
            target["video_key"] = video
        targets.append(target)
    payload = {"title": "冬日里的一碗面", "body_html": f"正文\\n\\n![配图](/files/{image})", "image_keys": [image], "targets": targets}
    invalid = dict(targets[0], video_key=video.replace("/1/", "/2/"))
    assert client.post("/api/distribute/items", headers=auth, json={**payload, "targets": [invalid]}).status_code == 400
    item = client.post("/api/distribute/items", headers=auth, json=payload)
    assert item.status_code == 201, item.text
    calls = []

    def fake(cmd, cwd, timeout):
        calls.append(cmd)
        if cmd[1] in ARTICLES:
            page = Path(cmd[cmd.index("--content-file") + 1])
            assert page.read_text().count("<img") == 1 and (page.parent / Path(image).name).exists()
            return {"returncode": 0, "stdout": json.dumps({"success": True, "status": "submitted"})}
        assert Path(cmd[cmd.index("--file")+1]).exists()
        return {"returncode": 0, "stdout": f"{cmd[1]} video upload submitted: video.mp4"}

    monkeypatch.setattr(social_upload, "run_command", fake)
    res = client.post("/api/distribute/run", headers=auth, json=[item.json()["id"]]).json()
    assert res["total"] == res["succeeded"] == len(targets), res
    assert {cmd[1] for cmd in calls} == ARTICLES | VIDEOS
    assert not list((social_upload.tool_root() / "cookies").glob("*.json"))
    assert {r["platform"] for r in client.get("/api/social/publish-logs", headers=auth).json()} == ARTICLES | VIDEOS


def test_login_persists_without_poll_and_qq_qr(client):
    auth = _login(client, "superadmin", TEST_PASSWORD)
    row = client.post("/api/social/accounts", headers=auth,
                      json={"name": "测试账号", "platform": "hupu"}).json()
    key = row["account_key"]
    path = social_upload.cookie_file(key, "hupu")
    qr = path.with_name(path.stem + "_qq_qrcode.png")

    def fake_login(*args, **kwargs):
        path.parent.mkdir(exist_ok=True)
        qr.write_bytes(b"qa")
        info = social_upload.login_status(row["id"], key, "hupu")
        assert "QQ" in info["message"] and info["qrcode"]
        path.write_text(json.dumps({"cookies": [{"name": "u", "value": "demo"}]}))

    social_upload._login_worker(row["id"], key, runner=fake_login, platform="hupu")
    assert not qr.exists() and not path.exists()
    with SessionLocal() as db:
        account = db.get(SocialAccount, row["id"])
        assert account.cookie_enc and account.cookie_status == "valid"
    assert not social_upload._login_sessions[row["id"]].get("cookie_text")


def test_diagnostics_hide_credentials_and_reject_false_success():
    detail = social_upload._error_from({
        "returncode": 1, "stdout": "cookie: demo_private_value",
        "stderr": "failure https://example.com/?secret=demo_secret",
    })
    assert "demo_private_value" not in detail and "demo_secret" not in detail
    assert not social_upload.submitted({"returncode": 0, "stdout": "not submitted"})
    assert social_upload.submitted({"returncode": 0, "stdout": "Xiaohongshu note upload submitted: 2 images"})


def test_attention_expiry_and_isolation(client):
    from app.services import verification
    from io import StringIO

    sup = _login(client, "superadmin", TEST_PASSWORD)
    editor = _login(client, "editor", TEST_PASSWORD)
    expires = (datetime.now() + timedelta(hours=2)).timestamp()
    account = client.post("/api/social/accounts", headers=sup, json={
        "name": "即将过期", "platform": "douyin", "cookie_json": json.dumps({
            "cookies": [{"name": "sessionid", "value": "test", "expires": expires}],
        }),
    }).json()
    res = client.get("/api/social/attention", headers=sup)
    assert "24 小时" in res.json()["notices"][0]["message"]
    assert "no-store" in res.headers["cache-control"]
    assert client.get("/api/social/attention", headers=editor).status_code == 200
    info = {"user_id": 88, "tenant_id": 1, "account_id": account["id"], "account_name": "模拟",
            "platform": "douyin", "item_id": 4, "title": "模拟标题"}
    pipe = StringIO()
    key = verification._event(info, None, {"kind": "sms", "remaining": 75, "message": "测试", "step": "x"}, pipe)
    try:
        assert not verification.list_pending({"tenant_id": 1, "user_id": 89}, True)
        with pytest.raises(LookupError):
            verification.respond({**info, "user_id": 89}, key, "submit", "123456")
        with pytest.raises(LookupError):
            verification.respond({**info, "tenant_id": 2}, key, "submit", "123456")
        with pytest.raises(ValueError):
            verification.respond(info, key, "send")
        verification.respond(info, key, "submit", "123456")
        with pytest.raises(ValueError):
            verification.respond(info, key, "submit", "123456")
        assert "123456" not in str(verification.list_pending(info))
        assert json.loads(pipe.getvalue())["action"] == "submit"
    finally:
        verification._event(info, key, {"kind": "end"}, pipe)


def test_real_pipe_parallel_prompts_and_progress(client, monkeypatch, tmp_path):
    import time
    import sys
    from concurrent.futures import ThreadPoolExecutor
    from app.services import verification

    sup = _login(client, "superadmin", TEST_PASSWORD)
    editor = _login(client, "editor", TEST_PASSWORD)
    accounts = [_social(client, sup, p) for p in ("douyin", "tencent", "xiaohongshu")]
    targets = [dict(account_id=a["id"], platform=a["platform"]) for a in accounts]
    video = client.post("/api/social/upload-video", headers=sup, files={
        "file": ("t.mp4", b"0000ftypisom", "video/mp4"),
    }).json()["key"]
    targets[1].update(mode="video", video_key=video)
    item = client.post("/api/distribute/items", headers=sup, json={
        "title": "三个账号", "body_html": "测试", "targets": targets, "image_keys": [_upload_image(client, sup)],
    }).json()
    # 走真实 OS 匿名管道，替换子进程为无网络的模拟发布窗口。
    bridge = tmp_path / "simulate.py"
    bridge.write_text("""
import os, sys, json, time, pathlib
def emit(**data):
    print(os.environ['OPS_EVENT_PREFIX']+json.dumps(data),flush=True)
if sys.argv[1] == 'douyin':
    emit(kind='sms',step='first',remaining=10,message='模拟短信',can_send=True)
    assert json.loads(input())['action'] == 'send'
    emit(kind='sms',step='second',remaining=10,message='请填写',can_send=False)
    assert json.loads(input())['code'] == '012345'
else:
    emit(kind='qr',step='first',remaining=10,message='模拟扫码',qr='dGVzdA==')
    for i in range(150):
        if pathlib.Path('qr-ok').exists(): break
        time.sleep(.05)
    else: raise ValueError()
emit(kind='end')
emit(kind='result',success=True)
""")
    monkeypatch.setattr(verification, "_bridge", bridge)
    monkeypatch.setattr(social_upload, "venv_python", lambda: sys.executable)
    original = social_upload.run_command
    def run(cmd, cwd, timeout):
        if cmd[1] == "xiaohongshu":
            return {"returncode": 0, "stdout": "submitted", "stderr": ""}
        return original(cmd, cwd, 12)
    monkeypatch.setattr(social_upload, "run_command", run)
    def get_prompts():
        return client.get("/api/social/attention", headers=sup).json()["prompts"]
    def wait_for(predicate):
        for _ in range(100):
            value = predicate()
            if value:
                return value
            time.sleep(.04)
        raise AssertionError("等待超时")

    with ThreadPoolExecutor(max_workers=1) as pool:
        job = pool.submit(client.post, "/api/distribute/run?background=true", headers=sup, json=[item["id"]])
        try:
            wait_for(lambda: len(get_prompts()) == 2)
            wait_for(lambda: client.get("/api/distribute/items", headers=sup).json()[0]["last_result"])
            current = client.get("/api/distribute/items", headers=sup).json()[0]
            assert current["status"] == "waiting"
            assert current["last_result"][0]["platform"] == "xiaohongshu"
            assert client.post("/api/distribute/run", headers=sup, json=[item["id"]]).status_code == 409
            prompts = {p["kind"]: p for p in get_prompts()}
            assert all("qr" not in p for p in prompts.values())
            qr = "/api/social/verification/" + prompts["qr"]["id"] + "/qr"
            assert client.get(qr, headers=editor).status_code == 404
            assert client.get(qr + "?tenant_id=2", headers=sup).status_code == 404
            assert client.get(qr, headers=sup).content == b"test"
            first = "/api/social/verification/" + prompts["sms"]["id"]
            assert client.post(first + "/send", headers=sup).status_code == 204
            key = wait_for(lambda: next((p["id"] for p in get_prompts()
                           if p["kind"] == "sms" and p["id"] != prompts["sms"]["id"]), None))
            assert client.post(first + "/send", headers=sup).status_code == 404
            url = "/api/social/verification/" + key + "/submit"
            headers = {**sup, "Content-Type": "text/plain"}
            bad = client.post(url, headers=headers, content="bad-value")
            assert bad.status_code == 400 and "bad-value" not in bad.text
            assert client.post(url, headers=headers, content="012345").status_code == 204
            wait_for(lambda: len(get_prompts()) == 1)
        finally:
            (tmp_path / "qr-ok").touch()
        assert job.result(timeout=10).status_code == 202
        assert not get_prompts()
        assert client.get(qr, headers=sup).status_code == 404
    current = client.get("/api/distribute/items", headers=sup).json()[0]
    assert current["status"] == "published", current["last_result"]
    assert len(current["last_result"]) == 3 and "012345" not in str(current)


def test_login_driver_environment_and_error(monkeypatch, tmp_path):
    import os
    import sys

    monkeypatch.setenv("NODE_OPTIONS", "--require=missing-host-module.cjs")
    monkeypatch.setenv("ELECTRON_RUN_AS_NODE", "1")
    monkeypatch.setenv("DOUYIN_LOGIN_HEADLESS", "1")
    monkeypatch.setenv("PLAYWRIGHT_BROWSERS_PATH", "/test/cache")
    command = [sys.executable, "-c", """
import os
assert not os.getenv('NODE_OPTIONS') and not os.getenv('ELECTRON_RUN_AS_NODE')
assert os.environ['DOUYIN_LOGIN_HEADLESS'] == '1'
assert os.environ['PLAYWRIGHT_BROWSERS_PATH'] == '/test/cache'
print('ok')
"""]
    result = social_upload.run_login_command(command, tmp_path, 5, account_id=-1, generation=1)
    assert result["stdout"].strip() == "ok"
    assert social_upload.run_command(command, tmp_path, 5)["stdout"].strip() == "ok"
    assert os.environ["NODE_OPTIONS"].endswith("missing-host-module.cjs")
    command[-1] = "raise Exception('Connection.init: Connection closed while reading from the driver')"
    with pytest.raises(social_upload.SocialUploadError, match="驱动启动失败") as exc:
        social_upload.run_login_command(command, tmp_path, 5, account_id=-1, generation=1)
    assert "Traceback" not in str(exc.value) and "File " not in str(exc.value)


def test_stale_login_cannot_replace_refreshed_process(monkeypatch, tmp_path):
    monkeypatch.setattr(social_upload, "_login_sessions", {-3: {"generation": 2}})
    with pytest.raises(social_upload.SocialUploadError, match="已刷新"):
        social_upload.run_login_command(["should-never-launch"], tmp_path, 5, account_id=-3, generation=1)
    assert -3 not in social_upload._login_processes


def test_channels_image_delivery_and_validation(client, monkeypatch):
    from pathlib import Path
    from app.services import verification
    auth = _login(client, "superadmin", TEST_PASSWORD)
    account = _social(client, auth, "tencent")
    key = _upload_image(client, auth)
    target = {"platform": "tencent", "account_id": account["id"], "mode": "image"}
    payload = {"title": "图文", "body_html": "正文", "image_keys": [key], "targets": [target]}
    for invalid in [
        {"title": "字" * 23}, {"image_keys": []}, {"image_keys": [key] * 19},
        {"image_keys": [key.replace("/1/", "/2/")]},
        {"targets": [dict(target, video_key="bad.mp4")]},
        {"targets": [dict(target, publish_at="2030-01-01 00:00")]},
        {"targets": [dict(target, platform="weibo")]},
    ]:
        assert client.post("/api/distribute/items", headers=auth, json={**payload, **invalid}).status_code == 400

    paths = []
    def fake(cmd, cwd, timeout):
        assert cmd[1:3] == ["tencent", "upload-note"] and verification.enabled(cmd)
        assert "--file" not in cmd and "--title=图文" in cmd
        paths.append(Path(cmd[cmd.index("--images") + 1]))
        assert paths[0].is_file()
        return {"returncode": 0, "stdout": "submitted", "stderr": ""}

    monkeypatch.setattr(social_upload, "run_command", fake)
    item = client.post("/api/distribute/items", headers=auth, json=payload)
    assert item.status_code == 201, item.text
    run = client.post("/api/distribute/run", headers=auth, json=[item.json()["id"]]).json()
    assert run["succeeded"] == 1, run
    assert len(paths) == 1 and not paths[0].exists()
    assert "图文" in run["results"][0]["detail"]

    # 话题和分隔符也占用视频号描述长度，超长时不得运行外部分发工具。
    long_payload = {**payload, "body_html": "字" * 999, "tags": ["门店"]}
    too_long = client.post("/api/distribute/items", headers=auth, json=long_payload)
    assert too_long.status_code == 201
    result = client.post("/api/distribute/run", headers=auth, json=[too_long.json()["id"]]).json()
    assert result["succeeded"] == 0 and "1000" in result["results"][0]["error"]
    assert len(paths) == 1

    assert client.get("/api/social/publish-logs", headers=auth).json()[0]["image_count"] == 1


def test_channels_qr_hidden_until_confirmed(client):
    auth = _login(client, "superadmin", TEST_PASSWORD)
    account = _social(client, auth, "tencent")
    path = social_upload.cookie_file(account["account_key"], "tencent")
    path.parent.mkdir(exist_ok=True)
    path.with_name(path.stem + "_login_qrcode_current.png").write_bytes(b"fake")
    url = f"/api/social/accounts/{account['id']}/login-status"
    session = social_upload._login_sessions[account["id"]] = {"status": "running"}
    assert client.get(url, headers=auth).json()["qrcode"]
    for phase in ("scanned", "verifying"):
        path.with_suffix(".phase").write_text(phase)
        row = client.get(url, headers=auth).json()
        assert row["phase"] == phase and not row["qrcode"] and row["status"] == "running"
    session.update(status="success")
    row = client.get(url, headers=auth).json()
    assert row["status"] == "success" and not row["qrcode"] and not row.get("phase")


@pytest.mark.parametrize("mode", ["image", "video"])
def test_channels_schedule_roundtrip(client, monkeypatch, mode):
    from app.services import verification
    auth = _login(client, "superadmin", TEST_PASSWORD)
    account = _social(client, auth, "tencent")
    target = {"platform": "tencent", "account_id": account["id"], "mode": mode}
    payload = {"title": "门店开放日预告", "body_html": "正文", "targets": [target]}
    if mode == "image":
        payload["image_keys"] = [_upload_image(client, auth)]
    else:
        target["video_key"] = client.post("/api/social/upload-video", headers=auth, files={
            "file": ("clip.mp4", b"0000ftypisom" + b"0" * 256, "video/mp4"),
        }).json()["key"]
    for invalid in ["bad", "  ", "2020-01-01 12:00", "2099-01-01 12:00"]:
        target["publish_at"] = invalid
        assert client.post("/api/distribute/items", headers=auth, json=payload).status_code == 400
    when = (datetime.now() + timedelta(days=2)).strftime("%Y-%m-%d 15:30")
    target["publish_at"] = when
    item = client.post("/api/distribute/items", headers=auth, json=payload)
    assert item.status_code == 201 and item.json()["targets"][0]["publish_at"] == when
    calls = []

    def fake(cmd, cwd, timeout):
        assert verification.enabled(cmd)
        assert cmd[1:3] == ["tencent", "upload-note" if mode == "image" else "upload-video"]
        calls.append(cmd[cmd.index("--schedule") + 1])
        return {"returncode": 0, "stdout": "submitted", "stderr": ""}

    monkeypatch.setattr(social_upload, "run_command", fake)
    result = client.post("/api/distribute/run", headers=auth, json=[item.json()["id"]]).json()
    assert calls == [when] and result["succeeded"] == 1, result
    assert result["results"][0]["publish_at"] == when
    assert "定时已提交" in result["results"][0]["detail"]


def test_toutiao_login_check_and_routing(client, monkeypatch):
    from types import SimpleNamespace
    from app.services import social_upload as sau
    auth = _login(client, "superadmin", TEST_PASSWORD)
    account = _social(client, auth, "toutiao")
    key = account["account_key"]
    assert key.startswith("t1_tt_")
    assert sau.cookie_file(key, "toutiao").name == f"toutiao_{key}.json"
    cmd = sau._login_command(key, "toutiao")
    assert cmd[1:5] == [str(sau.TOUTIAO_SCRIPT), "login", "--account", key]
    calls = []
    def fake(cmd, **kwargs):
        calls.append(cmd)
        assert cmd[1] == str(sau.TOUTIAO_SCRIPT)
        assert key in cmd
        if cmd[2] == "check":
            return SimpleNamespace(returncode=0, stdout="valid", stderr="")
        assert cmd[2] == "upload-article"
        from pathlib import Path
        path = Path(cmd[cmd.index("--content-file") + 1])
        assert path.read_text().count("<img") == 1
        html = path.read_text()
        assert "文章正文" in html and html.count("#天津美食#") == 1
        assert html.endswith("<p>#兰州牛肉面# #探店#</p>")
        return SimpleNamespace(returncode=0, stdout='{"success":true,"status":"draft"}', stderr="")
    monkeypatch.setattr(sau.subprocess, "run", fake)
    result = client.post(f"/api/social/accounts/{account['id']}/check", headers=auth)
    assert result.status_code == 200 and result.json()["valid"], result.text
    image = _upload_image(client, auth)
    target = {"platform":"toutiao", "mode":"article", "account_id":account["id"]}
    payload = {"title":"门店开放日说明", "body_html":f"文章正文 #天津美食#\n\n![配图](/files/{image})", "image_keys":[image], "targets":[target], "tags":["天津美食","#兰州牛肉面#","探店","探店"]}
    for extra in [{"publish_at":"2028-01-01 12:30"}, {"mode":"video"}, {"video_key":"video.mp4"}]:
        invalid = {**payload, "targets":[{**target, **extra}]}
        assert client.post("/api/distribute/items", headers=auth, json=invalid).status_code == 400
    item = client.post("/api/distribute/items", headers=auth, json=payload)
    assert item.status_code == 201, item.text
    result = client.post("/api/distribute/run", headers=auth, json=[item.json()["id"]]).json()
    assert result["succeeded"] == 0 and "确认" in result["results"][0]["error"], result
    assert len(calls) == 2
    assert not sau.cookie_file(key, "toutiao").exists()


def test_tenant_operates_only_its_own_channels_and_content(client, monkeypatch):
    one = _login(client, "admin", TEST_PASSWORD)
    two = _login(client, "chenxianggui", TEST_PASSWORD)
    editor = _login(client, "editor", TEST_PASSWORD)
    viewer = _login(client, "viewer", TEST_PASSWORD)
    a, b = _add_account(client, one), _add_account(client, two)
    assert (a["tenant_id"], b["tenant_id"]) == (1, 2)
    for endpoint in ("accounts", "publish-logs", "attention"):
        url = "/api/social/" + endpoint
        assert client.get(url + "?all=true", headers=one).status_code == 403
        assert client.get(url + "?tenant_id=2", headers=one).status_code == 403
        assert client.get(url, headers={**one, "X-Tenant-Id": "2"}).status_code == 403
    for headers, row in ((one, a), (two, b), (editor, a), (viewer, a)):
        assert [acc["id"] for acc in client.get("/api/social/accounts", headers=headers).json()] == [row["id"]]
    path = f"/api/social/accounts/{b['id']}"
    assert client.get(path + "/login-status", headers=one).status_code == 404
    assert client.post(path + "/login", headers=one).status_code == 404
    assert client.put(path, headers=one, json={"name": "越权"}).status_code == 404
    assert client.delete(path, headers=one).status_code == 404
    assert client.delete(f"/api/social/accounts/{a['id']}", headers=editor).status_code == 403
    assert client.post("/api/social/accounts", headers=viewer, json={"name": "只读"}).status_code == 403
    key = _upload_image(client, two)
    assert client.get("/files/" + key, headers=two).status_code == 200
    assert client.get("/files/" + key, headers=one).status_code == 403
    assert client.get("/files/" + key).status_code == 403  # 浏览器最后登录的是租户 1
    own = {"title": "租户二的内容", "body_html": "正文", "image_keys": [key],
           "targets": [{"platform": "douyin", "account_id": b["id"]}]}
    url = "/api/distribute/items"
    assert client.post(url, headers=one, json={**own, "image_keys": [_upload_image(client, one)]}).status_code == 400
    assert client.post(url, headers=one, json={**own, "targets": []}).status_code == 400
    assert client.post(url, headers=one, json={"title": "正文", "body_html": f"![图片](/files/{key})"}).status_code == 400
    assert client.post(url, headers=viewer, json=own).status_code == 403
    item = client.post(url, headers=two, json=own)
    assert item.status_code == 201, item.text
    iid = item.json()["id"]
    assert client.get(url, headers=one).json() == []
    assert client.patch(f"{url}/{iid}", headers=one, json={"title": "修改"}).status_code == 404
    assert client.delete(f"{url}/{iid}", headers=one).status_code == 404
    calls = []

    def send(account, *args, **kwargs):
        calls.append((account.tenant_id, account.id))
        return {"success": True, "error": None}

    monkeypatch.setattr(social_upload, "publish_note", send)
    assert client.post("/api/distribute/run", headers=one, json=[iid]).status_code == 400
    assert not calls
    assert client.post("/api/distribute/run", headers=two, json=[iid]).status_code == 200
    assert calls == [(2, b["id"])]
    assert client.get("/api/social/publish-logs", headers=one).json() == []
    assert len(client.get("/api/social/publish-logs", headers=two).json()) == 1
    client.post("/api/auth/logout")
    assert client.get("/files/" + key).status_code == 401
