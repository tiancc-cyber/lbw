"""视频号原生图文。仅在视频号助手实际展示图文上传表单时操作。"""
import argparse
import asyncio
import re
from urllib.parse import urlsplit

from patchright.async_api import Error
from channels_schedule import ChannelsScheduling
from sau_commands.arguments import resolve_account_file, schedule_value
from uploader.tencent_uploader.main import (TENCENT_HOME_URL, TencentNote,
    TENCENT_PUBLISH_STRATEGY_IMMEDIATE, TENCENT_PUBLISH_STRATEGY_SCHEDULED)


class NoteError(RuntimeError):
    pass


def surfaces(page):
    for frame in [page, *page.frames[1:]]:
        url = urlsplit(frame.url)
        if url.scheme == "https" and url.netloc == "channels.weixin.qq.com":
            yield frame


async def click_entry(page, pattern):
    for frame in surfaces(page):
        link = frame.get_by_text(re.compile(pattern)).filter(visible=True).first
        if await link.is_visible():
            await link.click(timeout=3500)
            return True
    return False


class ChannelsNote(ChannelsScheduling, TencentNote):
    def __init__(self, args, submit):
        super().__init__(image_paths=args.images, note=args.note, title=args.title,
                         tags=[t for t in args.tags.split(",") if t], publish_date=args.schedule or 0,
                         publish_strategy=(TENCENT_PUBLISH_STRATEGY_SCHEDULED if args.schedule
                                           else TENCENT_PUBLISH_STRATEGY_IMMEDIATE),
                         account_file=str(resolve_account_file("tencent", args.account)),
                         headless=not args.headed)
        self.submit = submit

    async def open_upload_page(self, page):
        # 默认的 1280px 窗口会把侧栏折叠，工作台加载完成后才有可展开的菜单。
        await page.set_viewport_size({"width": 1600, "height": 980})
        await page.goto(TENCENT_HOME_URL, wait_until="domcontentloaded", timeout=45000)

    async def switch_to_note_mode(self, page):
        expanded = menu = opened = False
        loop = asyncio.get_running_loop()
        deadline = loop.time() + 35
        while loop.time() < deadline:
            if "/login.html" in page.url or await page.locator('iframe[src*="qrconnect"]:visible').count():
                raise NoteError("登录态失效，请重新登录视频号")
            try:
                if opened:
                    for frame in surfaces(page):
                        picker = frame.locator('input[type=file][accept*="image" i], input[type=file][accept*=".jpg" i], input[type=file][accept*=".png" i]')
                        if await picker.count() == 1 and not await frame.locator('input[type=file][accept*="video" i],input[type=file][accept*=".mp4" i]').count():
                            self.form, self.picker = frame, picker
                            return
                elif await click_entry(page, r"^(发表|发布|新建|上传)(图文|图片)(动态)?$"):
                    opened = True
                elif not menu:
                    menu = await click_entry(page, r"^(图文|图文管理|图片动态)$")
                    if not menu and not expanded:
                        expanded = await click_entry(page, r"^内容管理$")
            except Error as exc:
                if page.is_closed():
                    raise NoteError("视频号助手窗口已关闭，未提交。") from exc
                # 工作台在切换栏目时会重建内容 iframe。
            await asyncio.sleep(.3)
        stage = "图文图片上传框" if opened else "发表图文按钮" if menu else "内容管理中的图文菜单"
        raise NoteError(f"视频号助手未加载{stage}，未提交。请检查工作台是否能打开「内容管理 → 图文 → 发表图文」。")

    async def upload_note_images(self, page):
        if len(self.image_paths) > 1 and not await self.picker.evaluate("el => el.multiple"):
            raise NoteError("当前图文表单不支持批量选图，未提交。")
        try:
            await self.picker.set_input_files(self.image_paths, timeout=15000)
        except Error as exc:
            raise NoteError("视频号图片选择失败，未提交。请检查图文上传框。") from exc
        if await self.form.locator('text=/上传失败|文件格式不支持|图片数量超限/').first.is_visible():
            raise NoteError("视频号配图上传失败，请核对图片格式和数量。")

    async def prepare_note_for_publish(self, page):
        title = self.form.locator('input[placeholder*="标题"]:visible, textarea[placeholder*="标题"]:visible').first
        body = self.form.locator('div.input-editor[contenteditable]:not([contenteditable=false]):visible, [contenteditable=true]:visible, '
                                 'textarea[placeholder*="描述"]:visible, textarea[placeholder*="正文"]:visible').first
        try:
            await body.wait_for(state="visible", timeout=20000)
        except Error as exc:
            raise NoteError("视频号图文正文输入框未加载，未提交。") from exc
        parts = [self.note]
        if await title.is_visible():
            await title.fill(self.title)
            if await title.input_value() != self.title:
                raise NoteError("视频号标题过长，请缩短后重试。")
        else:
            parts.insert(0, self.title)
        if self.tags:
            parts.append(" ".join("#" + tag for tag in self.tags))
        text = "\n".join(parts)
        size = len(text.encode("utf-16-le")) // 2
        if size > 1000:
            raise NoteError(f"视频号图文描述含话题共 {size} 个字符，最多 1000 个，请精简后提交。")
        await body.fill(text)
        await body.blur()
        await asyncio.sleep(.25)
        value = await body.evaluate("el => el.value ?? el.innerText")
        if " ".join(value.split()) != " ".join(text.split()):
            raise NoteError("视频号图文正文未完整填入，未提交。")
        # 必须等到所有配图都有预览，不能因文件选择完成便误提交部分图片。
        stable = 0
        for _ in range(120):
            if await self.form.get_by_text(re.compile("上传失败|文件格式不支持|图片数量超限")).first.is_visible():
                raise NoteError("配图上传失败，请检查格式和数量。")
            count = await self.form.locator(
                '[class*="upload"] img:visible, [class*="preview"] img:visible, '
                '[class*="image-item"] img:visible, [class*="pic-item"] img:visible, '
                '[class*="image-list"] img:visible, [class*="upload"] [style*="background-image"]:visible'
            ).evaluate_all("els => els.filter(el => el.tagName !== 'IMG' || (el.complete && el.naturalWidth > 0)).length")
            busy = self.form.locator('[class*="uploading"]:visible, [role=progressbar]:visible, .ant-upload-list-item-uploading:visible')
            stable = stable + 1 if count == len(self.image_paths) and not await busy.count() else 0
            if stable >= 3:
                value = await body.evaluate("el => el.value ?? el.innerText")
                if " ".join(value.split()) != " ".join(text.split()) or (
                        await title.is_visible() and await title.input_value() != self.title):
                    raise NoteError("视频号上传配图后标题或正文发生变化，未提交。")
                return
            await asyncio.sleep(.5)
        raise NoteError("未确认所有图片上传完成，未提交。请检查视频号助手。")

    async def submit_publish(self, page):
        await self.submit(page, "tencent", form=self.form, schedule=self.publish_date)


def parse_args(argv):
    parser = argparse.ArgumentParser()
    for arg in ("account", "title", "note", "tags"):
        parser.add_argument("--" + arg, required=True)
    parser.add_argument("--images", nargs="+", required=True)
    parser.add_argument("--schedule", type=schedule_value)
    parser.add_argument("--headed", action="store_true")
    return parser.parse_args(argv)
