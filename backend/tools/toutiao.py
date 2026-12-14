"""头条号图文适配器。登录态仅交给父进程加密保存，输出不包含二维码或凭证。"""
import argparse
import base64
from html import escape
from html.parser import HTMLParser
import mimetypes
import shutil
import subprocess
import asyncio
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlsplit

from patchright.async_api import async_playwright, Error

HOME = "https://mp.toutiao.com/"
EDITOR = HOME + "profile_v4/graphic/publish"
QR = "img.web-login-scan-code__content__qrcode-wrapper__qrcode:visible"
LOGIN = ".web-login-container:visible, .web-login-scan-code:visible"


class ToutiaoError(RuntimeError):
    pass


def official(page):
    url = urlsplit(page.url)
    return url.scheme == "https" and url.netloc == "mp.toutiao.com"


def atomic_write(path, data):
    tmp = path.with_suffix(path.suffix + ".part")
    try:
        with open(tmp, "wb", opener=lambda name, flags: os.open(name, flags, 0o600)) as f:
            f.write(data)
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


async def authenticated(ctx):
    # 未登录时也会短暂渲染创作菜单，并写入匿名访问 cookie。
    return any(c["name"] in {"sessionid", "sessionid_ss", "sid_tt", "sid_guard"} and c.get("value")
               for c in await ctx.cookies(HOME))


async def workspace(page):
    if not official(page) or not urlsplit(page.url).path.startswith("/profile"):
        return False
    if not await authenticated(page.context) or await page.locator(LOGIN).count():
        return False
    return bool(await page.get_by_text(re.compile("^(作品管理|创作首页|创作中心|发布作品|内容管理|数据助手|创作|发文)$")).filter(visible=True).count()
                or await page.locator('a[href*="/profile_v4/graphic/publish"]:visible, .ProseMirror[contenteditable=true]:visible').count())


async def save_state(ctx, path):
    state = await ctx.storage_state()
    if not await authenticated(ctx):
        raise ToutiaoError("toutiao_timeout")
    atomic_write(path, json.dumps(state).encode())


async def login(page, path):
    qr = path.with_name(path.stem + "_login_qrcode_current.png")
    phase = path.with_suffix(".phase")
    deadline = time.monotonic() + 215
    started = time.monotonic()
    verifying = None
    last = None
    while time.monotonic() < deadline and not page.is_closed():
        try:
            if last and await workspace(page):
                await save_state(page.context, path)
                return
            if last and official(page) and urlsplit(page.url).path.startswith("/profile"):
                if not verifying:
                    verifying = time.monotonic()
                    atomic_write(phase, b"verifying")
                    qr.unlink(missing_ok=True)
                if time.monotonic() - verifying > 25:
                    raise ToutiaoError("toutiao_timeout")
            elif official(page):
                panel = page.locator(".web-login-scan-code:visible").first
                if await panel.is_visible():
                    status = await panel.inner_text(timeout=1200)
                    if re.search("失效|已过期|已取消", status):
                        raise ToutiaoError("qr_expired")
                    if re.search("扫码成功|已扫码|请在手机", status):
                        if not phase.exists():
                            atomic_write(phase, b"scanned")
                        qr.unlink(missing_ok=True)
                    else:
                        img = page.locator(QR).first
                        if await img.count():
                            src = await img.evaluate("e=>e.complete && e.naturalWidth>50 && e.src")
                            if src and src != last:
                                data = await img.screenshot(timeout=2500)
                                atomic_write(qr, data)
                                phase.unlink(missing_ok=True)
                                last = src
                if last is None and time.monotonic() - started > 27:
                    raise ToutiaoError("qr_missing")
        except Error:
            if page.is_closed():
                break
        await asyncio.sleep(.4)
    raise ToutiaoError("hard_timeout")


async def logged_in(page):
    for _ in range(50):
        if await workspace(page):
            return True
        if official(page) and await page.locator(LOGIN).count():
            return False
        await asyncio.sleep(.3)
    raise ToutiaoError("头条号工作台未加载，请检查网络及账号入驻状态。")


class Article(HTMLParser):
    """仅使用运营平台已净化并暂存于本次任务目录的图文。"""
    def __init__(self, file):
        super().__init__()
        self.file = file
        self.images = []
        self.parts = []
        self.html = file.read_text(encoding="utf-8")
        self.feed(self.html)
        self.close()
        self.text = "".join(self.parts).strip()
        if not self.text:
            raise ToutiaoError("今日头条文章需要填写文字正文。")

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag != "img":
            return
        name = dict(attrs).get("src") or ""
        if not re.fullmatch(r"[a-f0-9]{32}\.(?:png|jpe?g|webp|bmp)", name):
            raise ToutiaoError("头条配图未能读取，请从编辑器重新上传。")
        path = self.file.parent / name
        if not path.is_file() or path.is_symlink():
            raise ToutiaoError("未找到头条配图，请重新上传。")
        self.images.append(path)

    def document(self, title):
        # 使用头条号自带的文档导入功能，保持图片和段落的顺序。
        executable = shutil.which("pandoc")
        if not executable and Path("/opt/homebrew/bin/pandoc").is_file():
            executable = "/opt/homebrew/bin/pandoc"
        if not executable:
            raise ToutiaoError("服务器缺少 Pandoc，无法导入带图文章。请管理员安装 Pandoc。")
        html = "<h1>" + escape(title) + "</h1>" + self.html
        for path in set(self.images):
            mime = mimetypes.guess_type(path.name)[0]
            data = base64.b64encode(path.read_bytes()).decode("ascii")
            html = html.replace(f'src="{path.name}"', f'src="data:{mime};base64,{data}"')
        result = subprocess.run([executable, "--sandbox", "--fail-if-warnings", "-f", "html", "-t", "docx"],
                                input=html.encode(), capture_output=True, timeout=45)
        if result.returncode or not result.stdout.startswith(b"PK"):
            raise ToutiaoError("头条图文转换失败，请检查图片是否损坏或格式不受支持。")
        doc = self.file.with_suffix(".docx")
        doc.write_bytes(result.stdout)
        return doc


def editor_page(page):
    if not official(page) or urlsplit(page.url).path.rstrip("/") != urlsplit(EDITOR).path:
        raise ToutiaoError("已离开头条号文章编辑页，未继续提交。请核对登录状态和作品记录。")


def compact(text):
    return re.sub(r"[\s\u200b\ufeff]+", "", text)


async def inspect_body(body):
    # 仅在副本去掉头条的占位组件，保留与提示词完全相同的真实原稿。
    return await body.evaluate("""el => {
      const copy = el.cloneNode(true);
      const hint = '.syl-placeholder.ProseMirror-widget[contenteditable="false"]';
      copy.querySelectorAll(hint).forEach(n => n.remove());
      return {
        text: copy.textContent,
        images: [...el.querySelectorAll('img')].filter(x => !x.closest(hint + ',[contenteditable=false] button'))
          .map(x => x.complete && x.naturalWidth > 0 && x.src.startsWith('https://')),
        busy: !!el.querySelector('[class*="uploading"],[role="progressbar"]'),
        media: !!copy.querySelector('video,audio,iframe,table,hr')
      };
    }""")


async def ensure_empty(field, body):
    state = await inspect_body(body)
    title = compact(await field.input_value())
    text = compact(state["text"])
    if state["busy"]:
        raise ToutiaoError("头条号编辑器正在上传内容，未覆盖或提交。请等待上传完成后再试。")
    parts = []
    if title:
        parts.append(f"标题 {len(title)} 字")
    if text:
        parts.append(f"正文 {len(text)} 字")
    if state["images"]:
        parts.append(f"图片 {len(state['images'])} 张")
    if state["media"]:
        parts.append("其他媒体或表格")
    if parts:
        raise ToutiaoError("头条号编辑页检测到" + "、".join(parts) + "，未覆盖或提交。请打开头条号发文页核对。")


async def import_article(page, article, title, field, body):
    editor_page(page)
    await ensure_empty(field, body)
    # 编辑器可见后仍可能异步恢复草稿。
    await asyncio.sleep(.65)
    editor_page(page)
    await ensure_empty(field, body)
    if article.images:
        doc = await asyncio.to_thread(article.document, title)
        editor_page(page)
        await ensure_empty(field, body)
        picker = page.locator('input[type=file][accept*="doc" i]')
        if await picker.count() == 1:
            await picker.set_input_files(doc, timeout=5000)
        else:
            entry = page.get_by_text(re.compile("^(导入文档|文档导入|导入Word|导入文章)$")).filter(visible=True).first
            if not await entry.is_visible():
                raise ToutiaoError("未找到头条号的文档导入入口，未发送带图文章。")
            async with page.expect_file_chooser(timeout=5000) as selected:
                await entry.click(timeout=3500)
            await (await selected.value).set_files(doc)
    else:
        # 让富文本编辑器走自己的粘贴处理程序，不改用户的系统剪贴板。
        await body.click()
        await ensure_empty(field, body)
        await body.evaluate("""(el, item) => {
            const data = new DataTransfer();
            data.setData('text/html', item.html);
            data.setData('text/plain', item.text);
            el.dispatchEvent(new ClipboardEvent('paste',{clipboardData:data,bubbles:true,cancelable:true}));
        }""", {"html": article.html, "text": article.text})
    deadline = time.monotonic() + (90 if article.images else 10)
    ready = 0
    while time.monotonic() < deadline:
        editor_page(page)
        await check_errors(page)
        status = await inspect_body(body)
        complete = (compact(status["text"]) == compact(article.text)
                    and len(status["images"]) == len(article.images)
                    and all(status["images"]) and not status["busy"])
        ready = ready + 1 if complete else 0
        if ready >= 3:
            break
        await asyncio.sleep(.4)
    else:
        if compact(status["text"]) != compact(article.text):
            raise ToutiaoError("头条号回读的正文与原文不一致，已停止。请检查导入结果和头条号草稿。")
        raise ToutiaoError(f"头条号配图未全部上传完成（{sum(status['images'])}/{len(article.images)}），未点击发布。")
    if await field.input_value() != title:
        await field.fill(title)
        await field.blur()
    await asyncio.sleep(.3)
    if await field.input_value() != title:
        raise ToutiaoError("头条号标题未完整填入，请检查标题长度。未提交。")
    final = await inspect_body(body)
    if compact(final["text"]) != compact(article.text) or final["images"] != status["images"] or final["busy"]:
        raise ToutiaoError("头条号正文或配图在填写标题时发生变化，已停止提交。")


async def check_errors(page):
    alerts = page.locator('[role="alert"]:visible, .ant-message:visible, .byte-message:visible, '
                          '[class*="error"]:visible, [role="dialog"]:visible, .byte-modal:visible')
    for message in await alerts.all_inner_texts():
        if not re.search("请|错误|失败|不符|至少|超过|限制|过短|过长|验证|异常|不能为空", message):
            continue
        for pattern, hint in [
            ("验证码|验证身份|安全验证|滑块", "需要本人验证，请打开头条号完成验证"),
            ("封面", "需要设置封面，请在头条号中检查封面选项"),
            ("原创|声明|授权|协议", "需要本人确认声明或授权，请到头条号处理"),
            ("标题", "标题不符合要求，请检查长度或格式"),
            ("图片|文档|上传", "文档或配图导入失败，请检查格式和大小"),
            ("频繁|上限|次数", "发文频率或数量受限，请稍后重试"),
            ("发布失败|提交失败|审核失败", "未通过发文检查，请核对账号权限和内容"),
        ]:
            if re.search(pattern, message):
                raise ToutiaoError(f"头条号提示{hint}。重试前请核对作品管理。")


async def submit_article(page, title):
    editor_page(page)
    preview = page.get_by_role("button", name=re.compile(r"^预览并发布$"))
    if not await preview.count():
        preview = page.get_by_text("预览并发布", exact=True).filter(visible=True)
    await check_errors(page)
    if await preview.count() != 1 or not await preview.is_enabled():
        raise ToutiaoError("头条号「预览并发布」按钮不可用，未提交。请核对必填项和账号权限。")
    editor_page(page)
    await preview.click(timeout=5000)
    confirm = page.get_by_role("button", name="确认发布", exact=True)
    for _ in range(40):
        editor_page(page)
        await check_errors(page)
        if await confirm.count() == 1 and await confirm.is_visible() and await confirm.is_enabled():
            break
        await asyncio.sleep(.3)
    else:
        raise ToutiaoError("头条号未进入发布确认页，未点击确认发布。请核对封面、声明和作品记录。")
    editor_page(page)
    try:
        await confirm.click(timeout=6000)
        for _ in range(100):
            if not official(page):
                break
            await check_errors(page)
            notice = page.locator('[role=status]:visible, [role=alert]:visible, .byte-message:visible, '
                                  '.ant-message:visible, [class*="toast"]:visible, [class*="message-success"]:visible')
            if any(re.fullmatch(r"(?:文章|作品)?(?:发布成功|发表成功|提交成功|已提交审核)(?:，等待审核)?[！!。]?", s.strip())
                   for s in await notice.all_inner_texts()):
                return
            if urlsplit(page.url).path.rstrip("/") == "/profile_v4/graphic/articles":
                item = page.get_by_text(title, exact=True).filter(visible=True)
                if await item.count() == 1 and await item.evaluate(
                        """e => /审核中|已发布|已发表/.test(e.parentElement.parentElement.innerText)"""):
                    return
            await asyncio.sleep(.35)
    except ToutiaoError:
        raise
    except Error:
        pass
    raise ToutiaoError("头条号已尝试确认发布，未取得明确回执。请先在「作品管理 → 文章」核对，避免重复发布。")


async def publish(page, title, path):
    article = Article(path)
    await page.goto(EDITOR, wait_until="domcontentloaded", timeout=30000)
    field = page.locator('textarea[placeholder*="标题"]:visible, input[placeholder*="标题"]:visible').first
    body = page.locator('.ProseMirror[contenteditable=true]:visible').first
    try:
        await body.wait_for(state="visible", timeout=16000)
        await field.wait_for(state="visible", timeout=6000)
    except Error as exc:
        raise ToutiaoError("未找到头条号图文编辑器，请检查账号是否完成入驻并拥有文章权限。") from exc
    await import_article(page, article, title, field, body)
    await submit_article(page, title)


async def run(args):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", args.account):
        raise ToutiaoError("头条号账号标识无效")
    path = Path("cookies") / ("toutiao_" + args.account + ".json")
    path.parent.mkdir(exist_ok=True, parents=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chromium", headless=not args.headed)
        try:
            ctx = await browser.new_context(storage_state=str(path) if args.action != "login" else None,
                                            viewport={"width": 1500, "height": 960}, locale="zh-CN")
            page = await ctx.new_page()
            page.set_default_timeout(12000)
            await page.goto(HOME, wait_until="domcontentloaded", timeout=30000)
            if args.action == "login":
                await login(page, path)
                return
            signed = await logged_in(page)
            if args.action == "check":
                if signed:
                    await save_state(ctx, path)
                print("valid" if signed else "invalid")
                return
            if not signed:
                raise ToutiaoError("今日头条登录态失效，请重新扫码。")
            await publish(page, args.title, args.content_file)
            # 平台已经确认提交，保存刷新后的会话失败也不能自动重发。
            try:
                await save_state(ctx, path)
            except (Error, OSError, ToutiaoError):
                pass
            print(json.dumps({"success": True, "status": "submitted"}))
        finally:
            await browser.close()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["login", "check", "upload-article"])
    parser.add_argument("--account", required=True)
    parser.add_argument("--headed", action="store_true")
    parser.add_argument("--headless", action="store_true")
    parser.add_argument("--content-file", type=Path)
    parser.add_argument("--title")
    args = parser.parse_args()
    try:
        asyncio.run(run(args))
    except ToutiaoError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
    except Exception:
        print("头条号网页连接异常，请检查网络、浏览器环境和头条号作品记录。", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
