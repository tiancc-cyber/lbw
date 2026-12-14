"""视频号助手图文和视频共用的定时控件。只有回读到目标时间才允许发表。"""
import asyncio
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit

CST = timezone(timedelta(hours=8))
DATE_FIELD = ('input[placeholder*="发表时间"]:visible, input[placeholder*="发布时间"]:visible, '
              'input[placeholder="请选择日期"]:visible')
TIME_FIELD = 'input[placeholder="请选择时间"]:visible'


class ScheduleError(RuntimeError):
    pass


def _check(surface, target):
    url = urlsplit(surface.url)
    if url.scheme != "https" or url.netloc != "channels.weixin.qq.com":
        raise ScheduleError("已离开视频号助手，未提交定时任务。")
    now = datetime.now(CST).replace(tzinfo=None)
    if target <= now + timedelta(hours=2) or target > now + timedelta(days=14):
        raise ScheduleError("视频号定时时间须在 2 小时后、14 天内，请重新选择。未提交。")


def _mode(surface):
    return surface.get_by_text("定时", exact=True).filter(visible=True).first


async def _selected(surface):
    mode = _mode(surface)
    if not await mode.is_visible():
        return False
    return await mode.evaluate("""el => {
        const label = el.closest('label,[role=radio],[role=checkbox]') || el.parentElement;
        const input = label.control || label.querySelector('input[type=radio],input[type=checkbox]');
        if (input) return input.checked;
        if (label.hasAttribute('aria-checked')) return label.getAttribute('aria-checked') === 'true';
        return /checked|selected|active/.test(label.className) || null;
    }""")


async def _matches(surface, target):
    field = surface.locator(DATE_FIELD)
    if await field.count() != 1 or not await field.is_enabled():
        return False
    value = (await field.input_value(timeout=1200)).strip()
    clock = surface.locator(TIME_FIELD)
    if await clock.count() == 1 and not re.search(r"\d:\d", value):
        value += " " + await clock.input_value(timeout=1200)
    fields = re.fullmatch(r"(\d{4})[-年/.](\d{1,2})[-月/.](\d{1,2})日?\s+(\d{1,2}):(\d{2})(?::00)?", value)
    return bool(fields and tuple(map(int, fields.groups())) == (
        target.year, target.month, target.day, target.hour, target.minute))


async def verify_schedule(surface, target):
    _check(surface, target)
    if await _selected(surface) is not True or not await _matches(surface, target):
        raise ScheduleError(f"视频号助手未确认定时 {target:%Y-%m-%d %H:%M}，已停止，未切换为立即发表。")


async def _pick_day(surface, target):
    month = surface.locator('.weui-desktop-picker__panel__label:visible').filter(has_text="月").first
    await month.wait_for(state="visible", timeout=3000)
    expected = re.compile(rf"(?<!\d)0?{target.month}月")
    if not expected.search(await month.inner_text()):
        await surface.locator('button.weui-desktop-btn__icon__right:visible').first.click(timeout=2000)
        await surface.locator('.weui-desktop-picker__panel__label:visible').filter(
            has_text=expected).first.wait_for(state="visible", timeout=2500)
    day = surface.locator('table.weui-desktop-picker__table a:visible:not([class*="disabled"]):not([class*="faded"]):not([aria-disabled=true])').filter(
        has_text=re.compile(rf"^\s*0?{target.day}\s*$"))
    await day.click(timeout=3000)


async def _set_time(surface, target):
    mode = _mode(surface)
    await mode.wait_for(state="visible", timeout=6000)
    if not await _selected(surface):
        await mode.click(timeout=4000)
    field = surface.locator(DATE_FIELD)
    await field.wait_for(state="visible", timeout=4500)
    if not await _matches(surface, target):
        if await field.is_editable():
            separate = await surface.locator(TIME_FIELD).count() == 1
            await field.fill(target.strftime("%Y-%m-%d" if separate else "%Y-%m-%d %H:%M"), timeout=2500)
            await field.press("Tab", timeout=2000)
        else:
            await field.click(timeout=3000)
            await _pick_day(surface, target)
        if not await _matches(surface, target):
            clock = surface.locator(TIME_FIELD)
            await clock.click(timeout=3000)
            await clock.fill(target.strftime("%H:%M"), timeout=2500)
            await clock.press("Tab", timeout=2000)
    if await surface.locator(".weui-desktop-picker__dd:visible").count():
        # Tab 只提交时间输入框，日历浮层仍然可能挡住发表按钮。
        await surface.get_by_text("定时发表", exact=True).filter(visible=True).first.click(timeout=3000)
    await asyncio.sleep(.35)
    await verify_schedule(surface, target)


class ChannelsScheduling:
    async def set_schedule_time_tencent(self, page, publish_date):
        surface = getattr(self, "form", page)
        _check(surface, publish_date)
        try:
            await _set_time(surface, publish_date)
        except ScheduleError:
            raise
        except Exception as exc:
            raise ScheduleError(f"视频号定时控件未能设置为 {publish_date:%Y-%m-%d %H:%M}，未点击发表。") from exc
