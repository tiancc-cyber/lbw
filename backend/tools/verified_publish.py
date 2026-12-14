"""sau 的单次投递入口。通过父子进程管道传递人工验证，平台自行判断验证结果。"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import queue
import re
import secrets
import sys
import threading
import time
import unicodedata
from urllib.parse import parse_qs, urlsplit

from channels_schedule import ChannelsScheduling, ScheduleError, verify_schedule

_actions = queue.Queue(maxsize=4)


class StopDelivery(RuntimeError):
    pass


def emit(**event):
    print("\n" + os.environ["OPS_EVENT_PREFIX"] + json.dumps(event), flush=True)


def read_actions():
    # 使用独立文件描述符，避免阻塞解释器退出。验证码仅存在本次进程的内存中。
    with os.fdopen(os.dup(sys.stdin.fileno()), "rb", buffering=0) as stream:
        for line in stream:
            _actions.put(json.loads(line))
    _actions.put({"action": "closed"})


def take_action(step):
    while not _actions.empty():
        data = _actions.get_nowait()
        if data.get("action") == "closed":
            raise StopDelivery("验证连接断开，请核对发布记录")
        if data.get("step") != step:
            continue
        if data["action"] == "cancel":
            raise StopDelivery("已停止等待验证，请先核对平台记录")
        return data
    return None


def check_page(page, host):
    url = urlsplit(page.url)
    if url.scheme != "https" or url.netloc != host:
        raise StopDelivery("已离开平台发布页，请检查登录状态和发布记录")


async def sms(page):
    """仅处理抖音创作者中心明确的短信验证弹窗，不接收密码或其他验证信息。"""
    field = page.locator('input[placeholder*="验证码"]:visible, input[autocomplete="one-time-code"]:visible').first
    verify = page.locator('div.uc-ui-verify_sms-verify_button:visible').first
    if not await verify.is_visible():
        verify = page.get_by_text("验证", exact=True).first
    if not await field.is_visible() or not await verify.is_visible():
        return False
    send = page.locator("text=/^(获取验证码|重新获取|重新发送)$/").first
    deadline = time.monotonic() + 300
    last_send = float("-inf")
    attempts = 0
    step = None
    offered = None
    message = "请按抖音提示完成短信验证。已收到短信可直接输入。"
    try:
        while await field.is_visible() and await verify.is_visible():
            check_page(page, "creator.douyin.com")
            remaining = deadline - time.monotonic()
            if remaining <= 0 or attempts >= 3:
                raise StopDelivery("短信验证超时或已达尝试上限，请核对平台记录")
            can_send = (time.monotonic() - last_send >= 60 and await send.is_visible()
                        and await send.is_enabled())
            if not step or can_send != offered:
                step = secrets.token_urlsafe(12)
                offered = can_send
                emit(kind="sms", step=step, remaining=remaining, message=message, can_send=can_send)
            reply = take_action(step)
            if not reply:
                await asyncio.sleep(.3)
                continue
            if reply["action"] == "send" and can_send:
                await send.click(timeout=5000)
                last_send = time.monotonic()
                message = "已请求短信，请查收后输入验证码。"
            elif reply["action"] == "submit":
                attempts += 1
                await field.fill(reply.pop("code"), timeout=5000)
                check_page(page, "creator.douyin.com")
                await verify.click(timeout=5000)
                for _ in range(20):
                    if not await field.is_visible():
                        break
                    await asyncio.sleep(.25)
                message = "平台尚未确认通过，请检查验证码后重试。"
            step = None
        return True
    finally:
        emit(kind="end")


async def scan(page):
    dialog = page.locator("div.weui-desktop-dialog__wrp:visible").filter(has_text="实名验证").first
    if not await dialog.is_visible():
        return False
    deadline = time.monotonic() + 600
    step = secrets.token_urlsafe(12)
    last = None
    try:
        while await dialog.is_visible():
            check_page(page, "channels.weixin.qq.com")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise StopDelivery("视频号实名验证超时，请核对平台记录")
            take_action(step)
            try:
                png = await dialog.screenshot(timeout=2500)
            except Exception:
                if not await dialog.is_visible():
                    break
                raise
            if png != last:
                emit(kind="qr", step=step, remaining=remaining, message="请使用视频号管理员微信扫描实名验证二维码。",
                     qr=base64.b64encode(png).decode("ascii"))
                last = png
            await asyncio.sleep(1.5)
        return True
    finally:
        emit(kind="end")


async def submit(page, platform, form=None, schedule=None):
    """只点击一次发布。验证期间暂停计时，弹窗消失后仍须看到平台回执。"""
    dy = platform == "douyin"
    host = "creator.douyin.com" if dy else "channels.weixin.qq.com"
    handle = sms if dy else scan
    check_page(page, host)
    await handle(page)
    origin = page.url
    surface = form or page
    if form:
        check_page(surface, host)
    name = re.compile(r"^发\s*布$" if dy else r"^发\s*[表布]$")
    button = surface.get_by_role("button", name=name).first
    if form and surface != page and not await button.is_visible():
        button = page.get_by_role("button", name=name).first
    label = "抖音" if dy else "视频号"
    try:
        await button.click(trial=True, timeout=20000)
    except Exception as exc:
        raise StopDelivery(f"{label}发布按钮不可用，系统未点击发布。请检查素材上传进度和必填项。") from exc
    check_page(page, host)
    if form:
        check_page(surface, host)
    if schedule:
        try:
            await verify_schedule(surface, schedule)
        except ScheduleError:
            raise
        except Exception as exc:
            raise StopDelivery("无法核实视频号定时设置，未点击发表。") from exc
    try:
        await button.click(timeout=5000)
        await wait_receipt(page, platform, origin, form, schedule)
    except StopDelivery:
        raise
    except Exception as exc:
        raise StopDelivery(f"{label}提交过程中连接中断，请先核对平台发布记录，避免重复发布。") from exc


async def success_notice(surface, text):
    # 正文也可能恰好是“发布成功”，只接受平台提示组件里的回执。
    return await surface.locator(
        'output:visible, [role="alert"]:visible, [role="status"]:visible, '
        '[class*="toast" i]:visible, [class*="message" i]:visible'
    ).filter(has_text=re.compile(r"^\s*" + text + r"[！!。]?\s*$")).count() > 0


_CHANNEL_WARNINGS = (
    ("定时|发表时间|发布时间", "定时时间不符合要求，请重新选择时间"),
    ("标题", "标题不符合要求，请核对长度和格式"),
    ("描述|正文|字数", "描述不符合要求，请核对含话题在内的总长度"),
    ("话题", "话题不符合要求，请检查话题格式"),
    ("图片|配图|上传|封面", "素材未通过检查，请检查图片格式、大小及上传状态"),
    ("声明|原创|协议|承诺|授权|阅读|同意|标注", "需要本人确认声明或授权，请在视频号助手中处理"),
    ("账号|权限|违规|限制|频繁", "当前账号发表受限，请在视频号助手检查账号权限和通知"),
    ("网络|系统繁忙", "网络或服务异常，请稍后核对记录"),
    ("验证|扫码", "需要本人验证，请在视频号助手中处理"),
    ("登录", "登录状态异常，请先在平台配置中检查登录状态"),
)


async def channels_feedback(surface, confirmed, schedule=None):
    """只处理明确的普通发表确认。协议、声明、风险提示等交由本人处理。"""
    check_page(surface, "channels.weixin.qq.com")
    alerts = surface.locator(
        'output:visible, [role=alert]:visible, [role=status]:visible, [class*="toast" i]:visible, '
        '.weui-desktop-tips:visible, .weui-desktop-global__tips:visible, .weui-desktop-form__tips_error:visible, '
        '.ant-message-notice-content:visible, [class*="error" i]:visible, [class*="message" i]:visible'
    )
    dialog = surface.locator(
        '[role=dialog]:visible, .weui-desktop-dialog__wrp:visible, .weui-desktop-dialog:visible, '
        '.ant-modal:visible, [class*="confirm-dialog"]:visible'
    ).first
    messages = await alerts.all_inner_texts()
    for message in messages:
        if re.fullmatch(r"(?:图文|作品|视频)?(?:已发表|发表成功|发布成功|定时发表成功|定时发布成功|已提交审核|提交成功，等待审核)[！!。]?", message.strip()):
            return "receipt"
    prompt = ""
    if await dialog.is_visible():
        prompt = (await dialog.inner_text(timeout=1200)).strip()
        if prompt:
            clean = re.sub(r"\s+", "", prompt)
            plain = re.fullmatch(
                r"(?:温馨提示|提示|发表确认|确认发表)?(?:是否|确定要?|确认要?)?(?:立即)?发[表布]"
                r"(?:该|这条|此|本条)?(?:图文|视频|作品|动态|内容)?(?:吗)?[？?]?"
                r"(?:取消)?(?:确定|确认|确认发表|立即发表|发表)(?:取消)?", clean
            )
            if schedule and plain:
                raise StopDelivery("视频号要求再次确认发表，弹窗未明确目标时间。已停止确认，请核对定时记录。")
            if plain and confirmed:
                # 确认按钮已点过，等待弹窗动画结束，不能重复点。
                return None
            if plain:
                ok = dialog.get_by_role("button", name=re.compile(r"^(确认发表|立即发表|确认|确定|发表)$"))
                if await ok.count() == 1:
                    check_page(surface, "channels.weixin.qq.com")
                    await ok.click(timeout=3000)
                    return "confirmed"
            messages.insert(0, prompt)
    for message in messages:
        if not message or (message != prompt and not re.search(
                "错误|失败|无法|请|不能|限制|超过|不符合|不可|不支持|至少|不能为空|重试|必填|不允许|异常|频繁|超出", message)):
            continue
        for pattern, hint in _CHANNEL_WARNINGS:
            if re.search(pattern, message):
                raise StopDelivery(f"视频号助手提示{hint}。重试前请先核对图文或视频列表。")
        if message == prompt:
            raise StopDelivery("视频号助手弹出了需要人工处理的对话框，未自动确认。请在助手中检查发表要求及记录。")
        if re.search("发表失败|发布失败|操作失败|提交失败", message):
            raise StopDelivery("视频号助手提示发表失败，请在助手中检查内容及账号通知。")
    return None


async def wait_receipt(page, platform, origin, form, schedule=None):
    dy = platform == "douyin"
    host = "creator.douyin.com" if dy else "channels.weixin.qq.com"
    handle = sms if dy else scan
    deadline = time.monotonic() + (90 if dy else 35)
    confirmed = False
    while time.monotonic() < deadline:
        check_page(page, host)
        url = urlsplit(page.url)
        if dy and url.path.rstrip("/") == "/creator-micro/content/manage" and "publish" in parse_qs(url.query).get("enter_from", []):
            return
        if not dy and page.url != origin:
            if url.path.rstrip("/") == "/platform/post/list":
                return
            if (form and urlsplit(origin).path.rstrip("/") == "/platform/post/finderNewLifeCreate"
                    and url.path.rstrip("/") == "/platform/post/finderNewLifePostList"):
                return
        before = time.monotonic()
        if await handle(page):
            deadline += time.monotonic() - before
            continue
        if dy:
            if await success_notice(page, "发布成功"):
                return
        else:
            surfaces = [page]
            if form and form != page and not form.is_detached():
                surfaces.append(form)
            for surface in surfaces:
                feedback = await channels_feedback(surface, confirmed, schedule)
                if feedback == "receipt":
                    return
                if feedback == "confirmed":
                    confirmed = True
                    break
        await asyncio.sleep(.25)
    if not dy:
        where = "仍停留在编辑页" if page.url == origin else "页面已跳转"
        raise StopDelivery(f"视频号已点击发表，{where}，未取得发表回执。请到视频号助手「内容管理」核对，系统不会自动重发。")
    raise StopDelivery("已点击发布，未收到平台回执。请先核对平台发布记录，避免重复提交。")


def normalized(text):
    # 富文本编辑器会插入零宽占位符和不换行空格。保留原文标点、大小写及字符顺序。
    return " ".join(unicodedata.normalize("NFC", text).replace("\u200b", "").replace("\ufeff", "").split())


async def editor_text(body):
    return await body.evaluate("""el => {
        if ('value' in el) return el.value;
        const copy = el.cloneNode(true);
        copy.querySelectorAll('br').forEach(n => n.replaceWith('\\n'));
        copy.querySelectorAll('p,div,li').forEach(n => { n.prepend('\\n'); n.append('\\n'); });
        return copy.textContent;
    }""")


async def fill_douyin_body(page, body, text, tags):
    """先校验正文，再逐个完成话题。只允许重填编辑框，绝不重试发布。"""
    expected = normalized(text)
    for attempt in range(2):
        check_page(page, "creator.douyin.com")
        await body.click(timeout=4000)
        await body.select_text(timeout=3000)
        if attempt == 0:
            # 原生插入事件让受控编辑器更新内部内容，避免填完立即被重绘覆盖。
            if text:
                await page.keyboard.insert_text(text)
            else:
                await page.keyboard.press("Backspace")
        else:
            await page.keyboard.press("Backspace")
            for index, line in enumerate(text.split("\n")):
                if index:
                    await page.keyboard.press("Shift+Enter")
                if line:
                    await page.keyboard.insert_text(line)
        await asyncio.sleep(.25)
        actual = normalized(await editor_text(body))
        if actual != expected:
            if not attempt:
                continue
            raise StopDelivery(f"抖音正文回读不一致（应有 {len(expected)} 字，读到 {len(actual)} 字，空白已合并），系统未点击发布。")
        if tags:
            # 浏览器在 macOS 下 Control+End 不一定能把光标移到最后。
            await body.evaluate("""el => {
                el.focus();
                if ('setSelectionRange' in el) return el.setSelectionRange(el.value.length, el.value.length);
                const range = document.createRange();
                range.selectNodeContents(el);
                range.collapse(false);
                const selection = getSelection();
                selection.removeAllRanges();
                selection.addRange(range);
            }""")
            for index, tag in enumerate(tags):
                if not index and text:
                    await page.keyboard.press("Space")
                await page.keyboard.type("#")
                await page.keyboard.insert_text(tag)
                await page.keyboard.press("Space")
                await page.keyboard.press("Escape")
        await body.blur()
        # 等话题转为富文本标签，分别核对正文与后缀，不能用正文里已有的同名词充数。
        for _ in range(5):
            await asyncio.sleep(.22)
            actual = normalized(await editor_text(body))
            suffix = actual[len(expected):].strip()
            remaining = suffix
            matched = 0
            for tag in tags:
                remaining = remaining.removeprefix("#").lstrip()
                if not remaining.startswith(normalized(tag)):
                    break
                remaining = remaining[len(normalized(tag)):].lstrip()
                matched += 1
            if actual.startswith(expected) and matched == len(tags) and not remaining:
                return
    if not actual.startswith(expected):
        raise StopDelivery("添加话题后抖音编辑器改动了正文，系统未点击发布。请检查正文和话题。")
    if matched < len(tags):
        raise StopDelivery(f"抖音第 {matched + 1} 个话题未能正确写入，系统未点击发布。请检查该话题是否包含空格或特殊字符。")
    raise StopDelivery("抖音编辑器出现额外内容，系统未点击发布。请检查话题和正文。")


async def prepare_douyin_note(page, note):
    """抖音可能在原页打开编辑器，按上传后的表单判断，不依赖特定跳转参数。"""
    host = "creator.douyin.com"
    stage = "打开图文上传页"
    try:
        check_page(page, host)
        await sms(page)
        await page.get_by_text("发布图文", exact=True).filter(visible=True).first.click(timeout=15000)
        stage = "选择图片"
        picker = page.locator('input[type=file][accept*="image" i]:not([accept*="video" i])')
        await picker.wait_for(state="attached", timeout=10000)
        # 同一个上传页有视频和图片两个选择器，等图文面板完成切换。
        await picker.locator("..").wait_for(state="visible", timeout=10000)
        check_page(page, host)
        await picker.set_input_files(note.image_paths, timeout=15000)
        title = page.locator('input[placeholder*="标题"]:not([placeholder*="商品"]):visible, '
                             'textarea[placeholder*="作品标题"]:visible').first
        body = page.locator('div.zone-container[contenteditable=true]:visible, '
                            'div[contenteditable=true][data-placeholder*="描述"]:visible, '
                            '[role=textbox][contenteditable=true]:visible, textarea[placeholder*="描述"]:visible').first
        error = page.get_by_text(re.compile("图片上传失败|上传失败|不支持该图片格式|图片尺寸不符合|图片大小超出|图片格式不支持")).first
        deadline = time.monotonic() + 45
        while True:
            check_page(page, host)
            start = time.monotonic()
            if await sms(page):
                deadline += time.monotonic() - start
            if await error.is_visible():
                raise StopDelivery("抖音提示图片上传失败，系统未点击发布。请检查图片大小、尺寸和格式。")
            if await title.is_visible() and await body.is_visible():
                break
            if time.monotonic() >= deadline:
                field = "正文输入框" if await title.is_visible() else "图文编辑页或标题输入框"
                raise StopDelivery(f"选择图片后抖音未加载{field}，系统未点击发布。请检查图片和创作者中心提示。")
            await asyncio.sleep(.35)
        stage = "填写图文标题"
        await title.fill(note.title, timeout=5000)
        if await title.input_value(timeout=3000) != note.title:
            raise StopDelivery("抖音标题未完整填入，系统未点击发布。请检查标题长度。")
        stage = "填写正文和话题"
        text = (note.note or "").strip()
        await fill_douyin_body(page, body, text, note.tags or [])
        if await title.input_value(timeout=3000) != note.title:
            raise StopDelivery("填写正文后抖音标题发生变化，系统未点击发布。")
        if await error.is_visible():
            raise StopDelivery("抖音配图上传失败，系统未点击发布。")
    except StopDelivery:
        raise
    except Exception as exc:
        raise StopDelivery(f"抖音{stage}失败，系统未点击发布。请检查创作者中心页面和素材。") from exc


def install_adapters():
    # 仅在此子进程中扩展已安装的 sau 上传器，保留它的登录检查、素材处理与命令解析。
    from sau_commands import douyin, tencent

    class Note(douyin.DouYinNote):
        async def upload_note_content(self, page):
            await prepare_douyin_note(page, self)
            if self.publish_strategy == douyin.DOUYIN_PUBLISH_STRATEGY_SCHEDULED and self.publish_date:
                try:
                    await self.set_schedule_time_douyin(page, self.publish_date)
                except Exception as exc:
                    raise StopDelivery("抖音定时设置失败，系统未点击发布。请核对定时时间。") from exc
            await submit(page, "douyin")

    class Video(ChannelsScheduling, tencent.TencentVideo):
        async def wait_for_realtime_verification(self, page, **kwargs):
            await scan(page)

        async def submit_publish(self, page):
            await scan(page)
            await self._dismiss_switch_account_dialog(page)
            await submit(page, "tencent", schedule=self.publish_date)

    douyin.DouYinNote = Note
    tencent.TencentVideo = Video


def main():
    sys.path.insert(0, os.getcwd())
    if sys.argv[1:2] == ["tencent"] and "--schedule" in sys.argv:
        os.environ["TZ"] = "Asia/Shanghai"
        if hasattr(time, "tzset"):
            time.tzset()
    import sau_cli

    if sys.argv[1:3] == ["tencent", "upload-note"]:
        from channels_note import ChannelsNote, NoteError, parse_args
        note = ChannelsNote(parse_args(sys.argv[3:]), submit)
        threading.Thread(target=read_actions, daemon=True).start()
        try:
            asyncio.run(note.main())
        except NoteError as exc:
            raise StopDelivery(str(exc)) from exc
        emit(kind="result", success=True)
        return
    install_adapters()
    args = sau_cli.build_parser().parse_args()
    if (args.platform, args.action) not in {("douyin", "upload-note"), ("tencent", "upload-video")}:
        raise StopDelivery("不支持此发布方式")
    threading.Thread(target=read_actions, daemon=True).start()
    status = asyncio.run(sau_cli.dispatch(args))
    if status:
        raise StopDelivery("提交失败，请确认账号和素材")
    emit(kind="result", success=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # 不向控制台输出异常堆栈、输入框内容或验证码。
        if isinstance(exc, (StopDelivery, ScheduleError)):
            reason = str(exc)
        elif "cookie is missing or expired" in str(exc).lower() or "cookie文件已失效" in str(exc):
            reason = "登录态失效，请在平台配置中重新登录"
        else:
            reason = "平台未确认提交，请检查登录状态、素材及平台发布记录"
        emit(kind="result", success=False, error=reason)
        sys.exit(1)
