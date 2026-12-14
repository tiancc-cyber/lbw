# -*- coding: utf-8 -*-
"""抖音扫码登录独立脚本：用 cookie(sessionid) 判定成功，替代 sau 的 URL/文案判定。

背景：sau 的 `_is_douyin_login_completed` 要求 URL 跳到 /creator-micro 且页面无
"二维码"元素；新版抖音登录后页面只要出现任何二维码图片（推广弹窗等）就会误判，
导致用户在手机上确认后网页端一直卡住。cookie 检测与页面文案/URL 无关，最稳。

由后端以 sau venv 的 python 运行（patchright 安装在该 venv），cwd=sau 根目录：
    python tools/douyin_login.py --account-file cookies/douyin_xxx.json --timeout 165

stdout 输出 JSON 行，便于后端与排查：
    {"event": "ready"|"navigated"|"qrcode_expired"|"refreshed"|"success"|"timeout"|"error", ...}

二维码 PNG 复用 sau 的落盘约定（cookies/{stem}_login_qrcode_{ts}.png），
后端 login-status 轮询逻辑无需改动；二维码失效时脚本会自动点击刷新并落新文件。
"""
import argparse
import asyncio
import json
import os
import sys
import time
from datetime import datetime
from pathlib import Path

# sau 根目录由后端以 cwd 提供，conf / utils / uploader 都在其中
sys.path.insert(0, os.getcwd())

from patchright.async_api import async_playwright  # noqa: E402
from utils.base_social_media import set_init_script  # noqa: E402
from uploader.douyin_uploader.main import _save_douyin_qrcode  # noqa: E402


LOG_PATH = Path(__file__).resolve().parent.parent / "data" / "douyin_login_debug.log"


def emit(payload: dict) -> None:
    line = json.dumps(payload, ensure_ascii=False)
    print(line, flush=True)
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as fh:
            # 持久日志只记事件和状态，避免写入登录链接、网页内容和账号信息。
            summary = {key: payload[key] for key in ("event", "headless", "n") if key in payload}
            fh.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {json.dumps(summary)}\n")
    except Exception:
        pass


async def run(account_file: str, timeout: int) -> int:
    # 默认有头模式：抖音对 headless 浏览器风控严格，扫码确认后常不 set sessionid，
    # 导致手机点了确认网页却一直卡在"需在手机上进行确认"。有头 + 反检测参数可绕过。
    # 若部署到无桌面环境，可设 DOUYIN_LOGIN_HEADLESS=1 退回无头。
    headless = os.environ.get("DOUYIN_LOGIN_HEADLESS", "0").lower() in ("1", "true", "yes")
    emit({"event": "launch", "headless": headless})
    async with async_playwright() as playwright:
        browser = await playwright.chromium.launch(
            headless=headless,
            channel="chromium",
            args=[
                "--no-sandbox",
                "--disable-blink-features=AutomationControlled",
                # 有头模式：窗口大一点、靠左上，避免被平台页面盖住或跑到屏幕外
                "--window-size=1120,860",
                "--window-position=80,60",
            ],
        )
        context = await browser.new_context(viewport={"width": 1080, "height": 780})
        context = await set_init_script(context)
        page = await context.new_page()
        await page.goto("https://creator.douyin.com/")
        qrcode_info = await _save_douyin_qrcode(page, account_file)
        qrcode_path = Path(qrcode_info["image_path"]) if qrcode_info.get("image_path") else None
        if not qrcode_path and headless:
            emit({"event": "qr_missing"})
            await browser.close()
            return 4
        # 有头模式把浏览器窗口跳到最前面，让用户一眼看到（无头下此调用无害）
        try:
            await page.bring_to_front()
        except Exception:
            pass
        emit({"event": "ready", "url": page.url})

        deadline = time.monotonic() + timeout
        last_url = page.url
        last_report = 0.0
        loop = 0
        scanned_focused = False
        while time.monotonic() < deadline:
            loop += 1
            # 成功判定：浏览器上下文出现 sessionid cookie（与页面文案/URL 无关）
            try:
                cookies = await context.cookies()
            except Exception as exc:
                emit({"event": "cookie_error", "message": str(exc)[:200]})
                cookies = []
            names = [c.get("name") for c in cookies if c.get("value")]
            has_session = any(n in ("sessionid", "sessionid_ss", "sid_tt", "sid_guard") for n in names)
            if has_session:
                emit({"event": "session_detected", "names": names, "url": page.url})
                await asyncio.sleep(2)  # 与 sau 一致：等登录态稳定后再抓 storage_state
                await context.storage_state(path=account_file)
                emit({"event": "success", "url": page.url})
                return 0  # 由 main() 统一关浏览器，避免此处 close 卡住

            if page.url != last_url:
                last_url = page.url
                emit({"event": "navigated", "url": last_url})

            # 每 5 秒写一条诊断报告：URL、cookie 名、关键登录文案，定位卡在哪一步
            now = time.monotonic()
            if now - last_report >= 5:
                last_report = now
                try:
                    markers = await page.evaluate(
                        """() => {
                            const t = document.body ? document.body.innerText.replace(/\\s+/g,' ').trim() : '';
                            return {
                                scan: t.includes('扫码登录'),
                                expired: t.includes('二维码失效'),
                                scanned: t.includes('已扫描') || t.includes('请在手机'),
                                confirm: t.includes('需在手机上进行确认') || t.includes('确认登录'),
                                verify: t.includes('验证') || t.includes('验证码'),
                            };
                        }"""
                    )
                except Exception as exc:
                    markers = {"error": str(exc)[:120]}
                emit({"event": "poll", "n": loop, "url": page.url, "cookies": names, "dom": markers})
                # 用户扫码成功后（页面提示需在手机上确认），把有头浏览器窗口再置前一次，
                # 方便用户在浏览器里直接完成确认/滑块等后续操作。
                if not scanned_focused and (markers.get("scanned") or markers.get("confirm")):
                    scanned_focused = True
                    try:
                        await page.bring_to_front()
                    except Exception:
                        pass
                    emit({"event": "scanned_focus"})

            # 二维码失效自动刷新（复用 sau 的点击方式：点文案的父容器）
            try:
                expired = page.get_by_text("二维码失效", exact=True)
                if await expired.count() and await expired.first.is_visible():
                    emit({"event": "qrcode_expired"})
                    await expired.first.locator("..").click()
                    await asyncio.sleep(1)
                    qrcode_info = await _save_douyin_qrcode(page, account_file, qrcode_path)
                    qrcode_path = Path(qrcode_info["image_path"]) if qrcode_info.get("image_path") else None
                    emit({"event": "refreshed", "qrcode": qrcode_info.get("image_path") or ""})
            except Exception as exc:  # 页面跳转瞬间 DOM 查询可能报错，忽略继续轮询
                emit({"event": "poll_warning", "message": str(exc)[:200]})

            await asyncio.sleep(1)

        emit({"event": "timeout", "url": last_url})
        return 2


def main() -> int:
    parser = argparse.ArgumentParser(description="Douyin QR login with cookie-based success detection")
    parser.add_argument("--account-file", required=True, help="storage_state 输出路径（cookies/douyin_xxx.json）")
    parser.add_argument("--timeout", type=int, default=165, help="等待扫码的最长秒数")
    args = parser.parse_args()
    try:
        # 整体加宽限超时：run 内部自己管 deadline，这里兜底防止 playwright 退出卡死。
        # 成功时 run 会写好 account_file 并 return 0；cookie 已落盘，后续关闭失败也不影响。
        return asyncio.run(asyncio.wait_for(run(args.account_file, args.timeout), timeout=args.timeout + 20))
    except asyncio.TimeoutError:
        emit({"event": "hard_timeout", "message": "强制退出（浏览器关闭超时）"})
        os._exit(3)  # 绕过 playwright 清理，确保进程真的退出，worker 不再卡住
    except Exception as exc:
        emit({"event": "error", "message": str(exc)[:1000]})
        return 1


if __name__ == "__main__":
    sys.exit(main())
