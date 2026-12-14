"""视频号助手交互登录。只在官方工作台出现已登录控件后保存。"""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit

sys.path.insert(0, os.getcwd())
from patchright.async_api import async_playwright, Error
from sau_commands.arguments import resolve_account_file
from uploader.tencent_uploader.main import TENCENT_HOME_URL, TENCENT_LOGIN_URL, _build_launch_kwargs

VIEWPORT = {"width": 1600, "height": 980}


def atomic_write(path, data):
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        with open(tmp, "wb", opener=lambda p, flags: os.open(p, flags, 0o600)) as stream:
            stream.write(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


async def workspace(page):
    url = urlsplit(page.url)
    if url.scheme != "https" or url.netloc != "channels.weixin.qq.com" or not (
        url.path == "/platform" or url.path.startswith("/platform/")
    ):
        return False
    if await page.locator('iframe[src*="qrconnect"]:visible, iframe[src*="login-for-iframe"]:visible, img.qrcode:visible').count():
        return False
    return bool(await page.locator(
        '.finder-ui-desktop-menu__wrp .finder-ui-desktop-menu__name:visible:text-is("内容管理"), '
        '.finder-ui-desktop-menu__wrp .common-menu-item.account-info:visible, '
        'button:visible:has-text("发表视频"), button:visible:has-text("发表图文"), '
        'a[href*="/platform/post/"]:visible, [class*="menu"]:visible:text-is("内容管理")'
    ).count())


async def verify_state(browser, state):
    # 验证真正存下来的会话，不能因为尚未跳回登录页就判定成功。
    ctx = await browser.new_context(storage_state=state, viewport=VIEWPORT)
    try:
        page = await ctx.new_page()
        await page.goto(TENCENT_HOME_URL, wait_until="domcontentloaded", timeout=20000)
        for _ in range(60):
            if await workspace(page):
                return await ctx.storage_state(indexed_db=True)
            if "/login.html" in page.url or await page.locator('iframe[src*="qrconnect"]:visible').count():
                return None
            await asyncio.sleep(.2)
        raise RuntimeError("workspace_timeout")
    finally:
        await ctx.close()


async def login(browser, path):
    ctx = await browser.new_context(viewport=VIEWPORT)
    page = await ctx.new_page()
    path.parent.mkdir(parents=True, exist_ok=True)
    phase = path.with_suffix(".phase")
    qr = path.with_name(path.stem + "_login_qrcode_current.png")
    await page.goto(TENCENT_LOGIN_URL, wait_until="domcontentloaded")
    previous = None
    verifying_at = None
    loop = asyncio.get_running_loop()
    for _ in range(800):
        if page.is_closed():
            raise RuntimeError("login_closed")
        try:
            # 手机快速确认时可能没有观察到扫码提示，工作台加载期间也不能继续显示旧码。
            location = urlsplit(page.url)
            if (location.netloc == "channels.weixin.qq.com" and location.path.startswith("/platform")
                    and verifying_at is None):
                verifying_at = loop.time()
                atomic_write(phase, b"verifying")
                qr.unlink(missing_ok=True)
                previous = None
            if verifying_at is not None and loop.time() - verifying_at >= 18:
                raise RuntimeError("workspace_timeout")
            if await workspace(page):
                # 已在受信任域名上看到登录后的账号菜单。避免再开窗口加载一遍工作台。
                state = await asyncio.wait_for(ctx.storage_state(indexed_db=True), timeout=5)
                if not any(c.get("value") and c.get("domain", "").lstrip(".") in
                           {"qq.com", "weixin.qq.com", "channels.weixin.qq.com"}
                           for c in state.get("cookies", [])):
                    raise RuntimeError("invalid_session")
                atomic_write(path, json.dumps(state).encode())
                return
            for frame in page.frames:
                url = urlsplit(frame.url)
                if url.scheme != "https" or url.netloc not in {"open.weixin.qq.com", "channels.weixin.qq.com"}:
                    continue
                if await frame.locator('.js_wx_after_scan:visible, #wx_after_scan:visible, .qr-tip:visible:has-text("已扫码"), .qr-tip:visible:has-text("手机上进行确认")').count():
                    if not phase.exists():
                        atomic_write(phase, b"scanned")
                    qr.unlink(missing_ok=True)
                    previous = None
                    break
                if await frame.locator('.js_wx_after_cancel:visible, .js_refresh_qrcode_mask:visible, .refresh-tip:visible:has-text("过期")').count():
                    raise RuntimeError("qr_expired")
                switch = frame.locator(".js_switchToNormal:visible").first
                if await switch.count():
                    await switch.click(timeout=1200)
                    break
                img = frame.locator("img.js_qrcode_img:visible, img.qrcode:visible, .login-qrcode-wrap canvas:visible").first
                if await img.count():
                    src = await img.evaluate("el => el.tagName === 'CANVAS' ? 'canvas' : el.naturalWidth > 0 && el.src")
                    if src and src != previous:
                        png = await img.screenshot(timeout=1800)
                        atomic_write(qr, png)
                        phase.unlink(missing_ok=True)
                        verifying_at = None
                        previous = src
                    break
        except Error:
            # 扫码跳转会替换 iframe，下一轮检查新页面。
            if page.is_closed():
                raise RuntimeError("login_closed")
        await asyncio.sleep(.25)
    raise TimeoutError("hard_timeout")


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["login", "check"])
    parser.add_argument("--account", required=True)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--headless", action="store_true")
    args = parser.parse_args()
    path = Path(resolve_account_file("tencent", args.account))
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(**_build_launch_kwargs(headless=not args.headed))
        try:
            if args.action == "check":
                state = await verify_state(browser, json.loads(path.read_text()))
                if state:
                    atomic_write(path, json.dumps(state).encode())
                print("valid" if state else "invalid")
                return
            await login(browser, path)
        finally:
            await browser.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except Exception as exc:
        print(str(exc) if str(exc) in {"qr_expired", "invalid_session", "hard_timeout", "workspace_timeout", "login_closed"} else "channels_login_failed")
        sys.exit(1)
