"""单进程分发的人机交互。仅发起人能操作，验证数据不进数据库、命令行或日志。"""
from __future__ import annotations

import json
import os
import re
import secrets
import subprocess
import signal
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from pathlib import Path

from ..core.security import decrypt_credential
from .browser_runtime import browser_env

_bridge = Path(__file__).resolve().parents[2] / "tools" / "verified_publish.py"
_delivery = ContextVar("delivery", default=None)
_lock = threading.Lock()
_pending: dict[str, dict] = {}


@contextmanager
def delivery(ctx, item_id, title, account):
    token = _delivery.set(dict(tenant_id=ctx["tenant_id"], user_id=ctx["user_id"],
                               item_id=item_id, title=title, account_id=account.id,
                               account_name=account.name, platform=account.platform))
    try:
        yield
    finally:
        _delivery.reset(token)


def enabled(cmd):
    info = _delivery.get()
    return (info is not None and info["platform"] == cmd[1]
            and (cmd[1], cmd[2]) in {("douyin", "upload-note"), ("tencent", "upload-video"), ("tencent", "upload-note")})


def _owned(row, ctx, all_tenants=False):
    return (row["user_id"] == ctx["user_id"]
            and (all_tenants or row["tenant_id"] == ctx["tenant_id"])
            and row["deadline"] > time.monotonic())


def list_pending(ctx, all_tenants=False):
    with _lock:
        return [{
            **{k: row[k] for k in ("id", "tenant_id", "item_id", "title", "account_id",
                                     "account_name", "platform", "kind", "message", "busy")},
            "remaining": max(0, int(row["deadline"] - time.monotonic())),
            "can_send": row["can_send"] and not row["busy"],
        } for row in _pending.values() if _owned(row, ctx, all_tenants)]


def qr_image(ctx, key):
    with _lock:
        row = _pending.get(key)
        if not row or not _owned(row, ctx) or row["kind"] != "qr":
            return None
        return row["qr"]


def respond(ctx, key, action, code=""):
    """一次挑战只允许一个在途操作。错误码由平台判定，重试使用新的挑战标识。"""
    with _lock:
        row = _pending.get(key)
        if not row or not _owned(row, ctx):
            raise LookupError("验证已结束或已更新，请刷新")
        if row["busy"]:
            raise ValueError("正在等待平台回应")
        if action == "submit":
            if row["kind"] != "sms" or not re.fullmatch("[0-9]{4,8}", code):
                raise ValueError("请输入 4 至 8 位数字验证码")
        elif action == "send":
            if not row["can_send"] or row["kind"] != "sms":
                raise ValueError("当前无法请求短信")
        elif action != "cancel":
            raise ValueError("未知操作")
        row["busy"] = True
        reply = {"step": row["step"], "action": action}
        if action == "submit":
            reply["code"] = code
        try:
            row["pipe"].write(json.dumps(reply) + "\n")
            row["pipe"].flush()
        except (OSError, ValueError):
            _pending.pop(key, None)
            raise LookupError("验证会话已结束") from None


def _event(info, current, event, pipe):
    with _lock:
        if current:
            _pending.pop(current, None)
        kind = event.get("kind")
        if kind == "end":
            return None
        if (info["platform"], kind) not in {("douyin", "sms"), ("tencent", "qr")}:
            return None
        key = secrets.token_urlsafe(24)
        _pending[key] = dict(
            **info, id=key, kind=kind, step=event["step"], pipe=pipe, busy=False,
            can_send=bool(event.get("can_send")), qr=event.get("qr"),
            deadline=time.monotonic() + min(600, float(event["remaining"])),
            message=event["message"],
        )
        return key


def run(python, cmd, cwd, timeout):
    """只解析专用子进程事件，忽略浏览器输出，避免记录个人验证数据。"""
    info = _delivery.get()
    nonce = secrets.token_hex(24)
    proc = subprocess.Popen(
        [python, "-u", str(_bridge), *cmd[1:]], cwd=cwd,
        env={**browser_env(), "OPS_EVENT_PREFIX": nonce},
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8", errors="replace", start_new_session=os.name == "posix",
    )
    current = None
    error = "未收到发布回执，请先核对平台记录"
    confirmed = False
    def terminate():
        if os.name == "posix":
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        else:
            proc.kill()

    timer = threading.Timer(timeout, terminate)
    timer.daemon = True
    timer.start()
    try:
        for line in proc.stdout:
            if not line.startswith(nonce):
                continue
            event = json.loads(line[len(nonce):])
            if event["kind"] == "result":
                confirmed = event.get("success") is True
                error = event.get("error") or error
            else:
                current = _event(info, current, event, proc.stdin)
        status = proc.wait()
        if not timer.is_alive():
            error = "发布等待超时，请先核对平台记录"
        if confirmed and status == 0:
            return {"returncode": 0, "stdout": "submitted", "stderr": ""}
        return {"returncode": 1, "stdout": "", "stderr": error}
    finally:
        timer.cancel()
        with _lock:
            _pending.pop(current, None)
        if proc.poll() is None:
            terminate()
            proc.wait()
        proc.stdin.close()
        proc.stdout.close()


def login_notice(account, now=None):
    """本地提示，不发起后台登录或远程发布。会话 Cookie 可能没有可靠的到期时间。"""
    if not account.cookie_enc:
        return "未登录，请完成账号登录"
    if account.cookie_status == "invalid":
        return "登录已失效，请重新登录"
    now = now or datetime.utcnow()
    try:
        payload = json.loads(decrypt_credential(account.cookie_enc, account.tenant_id))
        names = {"douyin": {"sessionid", "sessionid_ss"},
                 "tencent": {"sessionid", "session_key", "slave_sid"}}.get(account.platform, set())
        dates = [datetime.utcfromtimestamp(c["expires"]) for c in payload["cookies"]
                 if c.get("name") in names and isinstance(c.get("expires"), (float, int))
                 and c["expires"] > 0]
    except Exception:
        return "登录信息无法读取，请重新登录"
    if dates and min(dates) <= now + timedelta(hours=24):
        if min(dates) <= now:
            return "登录凭证可能已过期，请检查"
        return "登录凭证将在 24 小时内到期，请检查"
    if account.cookie_status != "valid":
        return "登录状态待检查"
    last = max(account.last_login_at or datetime.min, account.last_check_at or datetime.min)
    if last < now - timedelta(hours=24):
        return "超过 24 小时未确认登录状态，建议发布前检查"
    return None
