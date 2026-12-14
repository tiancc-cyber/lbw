"""在分发工具解释器下，用断网的 Chromium 验证页面交互，不读取任何账号。"""
import asyncio
import base64
from tempfile import TemporaryDirectory
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import verified_publish as bridge
from patchright.async_api import async_playwright


class OfflinePage:
    """本地测试页面仅模拟页面地址，所有内容都来自 set_content。"""
    def __init__(self, page, host):
        self.page = page
        self.url = "https://" + host + "/"

    def __getattr__(self, key):
        return getattr(self.page, key)


async def check_channels_schedule(page, args):
    from datetime import datetime, timedelta
    from channels_note import ChannelsNote
    from channels_schedule import CST, ScheduleError
    from sau_commands.arguments import schedule_value
    target = (datetime.now(CST) + timedelta(days=3)).replace(hour=16, minute=37, second=0, microsecond=0, tzinfo=None)
    args.schedule = schedule_value(target.strftime("%Y-%m-%d %H:%M"))
    note = ChannelsNote(args, bridge.submit)
    assert note.publish_strategy == "scheduled" and note.publish_date == target
    note.form = page
    await page.set_content(f"""
      <label><input name="mode" type="radio" id="now" checked>不定时</label>
      <label><input name="mode" type="radio" onchange="document.querySelector('#date').hidden=false"><span>定时</span></label>
      <div onclick="document.querySelector('section').hidden=true">定时发表</div>
      <input id="date" hidden readonly placeholder="请选择发表时间" value="2025-01-01 01:00"
       onclick="document.querySelector('section').hidden=false;document.querySelector('#clock').value=this.value.slice(-5)">
      <section class="weui-desktop-picker__dd" hidden>
        <span class="weui-desktop-picker__panel__label">{target.month}月</span>
        <table class="weui-desktop-picker__table"><tr><td>
          <a class="weui-desktop-picker__faded">{target.day}</a>
          <a onclick="document.querySelector('#date').value='{target:%Y-%m-%d} 01:00'">{target.day}</a>
        </td></tr></table>
        <input id="clock" placeholder="请选择时间" onchange="document.querySelector('#date').value='{target:%Y-%m-%d} '+this.value">
      </section>
      <button id="publish" onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('output').hidden=false">发表</button>
      <output hidden>定时发表成功</output>
    """)
    await note.set_schedule_time_tencent(page, target)
    date = page.locator("#date")
    assert await date.input_value() == target.strftime("%Y-%m-%d %H:%M")
    for change in ["el.value=el.value.slice(0,-2)+'00'", "document.querySelector('#now').click()"]:
        await date.evaluate("el=>" + change)
        try:
            await note.submit_publish(page)
        except ScheduleError:
            assert not await page.locator("#publish").get_attribute("data-count")
        else:
            raise AssertionError("定时时间或模式失效时必须停止")
        await note.set_schedule_time_tencent(page, target)
    await asyncio.wait_for(note.submit_publish(page), 5)
    assert await page.locator("#publish").get_attribute("data-count") == "1"
    print("视频号定时通过，分钟回读、模式重置、时间偏差拦截与单次提交")


async def check():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chromium", headless=True)
        context = await browser.new_context(offline=True)
        raw = await context.new_page()
        page = OfflinePage(raw, "creator.douyin.com")
        await raw.set_content("""
        <button onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('section').hidden=false">发布</button>
        <section hidden><input placeholder="验证码">
        <button onclick="this.hidden=true">获取验证码</button>
        <button onclick="if(document.querySelector('input').value==='012345')this.parentNode.hidden=true">验证</button>
        </section>
        """)
        events = []

        def reply(**e):
            events.append(e["kind"])
            if e["kind"] == "end":
                page.url = "https://creator.douyin.com/creator-micro/content/manage?enter_from=publish"
            else:
                bridge._actions.put({"step": e["step"], "action": "send" if e["can_send"] else "submit",
                                    "code": "999999" if len(events) == 2 else "012345"})

        bridge.emit = reply
        await asyncio.wait_for(bridge.submit(page, "douyin"), timeout=20)
        assert events == ["sms", "sms", "sms", "end"] and await raw.locator("button").first.get_attribute("data-count") == "1", events

        page = OfflinePage(raw, "channels.weixin.qq.com")
        await raw.set_content("""
        <button onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('div').hidden=false">发表</button>
        <div class="weui-desktop-dialog__wrp" hidden>实名验证 · 本机测试</div>
        """)
        events.clear()

        def scan(**e):
            events.append(e["kind"])
            if e["kind"] == "qr":
                assert base64.b64decode(e["qr"]).startswith(b"\x89PNG")
                asyncio.create_task(raw.locator("div").evaluate("el=>el.hidden=true"))
            if e["kind"] == "end":
                page.url = "https://channels.weixin.qq.com/platform/post/list"

        bridge.emit = scan
        await asyncio.wait_for(bridge.submit(page, "tencent"), timeout=15)
        assert events == ["qr", "end"] and await raw.locator("button").first.get_attribute("data-count") == "1", events
        # 使用真实 Playwright 文件选择与编辑事件，全程离线，不读取业务登录态。
        sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "social-auto-upload"))
        import channels_login
        from channels_note import ChannelsNote, parse_args
        page.url = "https://channels.weixin.qq.com/platform"
        await raw.set_content('<div>内容管理</div>')
        assert not await channels_login.workspace(page)
        await raw.set_content('<button>发表视频</button><img class="qrcode" width="20" height="20">')
        assert not await channels_login.workspace(page)
        await raw.set_content("""
        <button hidden onclick="throw Error()">图文</button>
        <button onclick="document.querySelector('#submenu').hidden=false">内容管理</button>
        <button id="submenu" hidden onclick="document.querySelector('#create').hidden=false">图文</button>
        <button id="create" hidden onclick="document.querySelector('section').hidden=false">发表图文</button>
        <section hidden>
          <input type="file" accept="image/*" multiple
            onchange="for(const file of this.files){const img=new Image();img.src=window.URL.createObjectURL(file);document.querySelector('.preview').append(img)}">
          <div class="preview"></div>
          <input placeholder="请输入标题">
          <div contenteditable class="input-editor" style="min-height:30px"></div>
          <button id="send" onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('output').hidden=false">发表</button>
          <output hidden>发表成功</output>
        </section>
        """)
        assert not await channels_login.workspace(page)
        await raw.locator("button").nth(1).evaluate("e => e.className='menu'")
        assert await channels_login.workspace(page)
        with TemporaryDirectory() as folder:
            paths = [str(Path(folder) / name) for name in ("1.png", "2.png")]
            for file in paths:
                await raw.screenshot(path=file)
            args = parse_args(["--account", "offline_probe", "--title=标题", "--note=这是图文正文",
                               "--tags=美食,门店", "--images", *paths])
            note = ChannelsNote(args, bridge.submit)
            await asyncio.wait_for(note.upload_note_content(page), 10)
            assert await raw.locator("input[placeholder]").input_value() == "标题"
            assert "#门店" in await raw.locator(".input-editor").inner_text()
            await asyncio.wait_for(note.submit_publish(page), 10)
            assert await raw.locator("#send").get_attribute("data-count") == "1"
            await raw.set_content("""
            <button id="post" onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('section').hidden=false">发表</button>
            <section role="dialog" hidden>确认发表该图文吗？<button>取消</button>
              <button onclick="this.parentElement.hidden=true;document.querySelector('output').hidden=false">确定</button></section>
            <output hidden>已提交审核</output>""")
            await asyncio.wait_for(bridge.submit(page, "tencent", form=page), 6)
            assert await raw.locator("#post").get_attribute("data-count") == "1"
            for markup, expected in [
                ('<div role="alert">描述字数超过限制</div>', '描述'),
                ('<div role="dialog">请确认声明<button onclick="this.remove()">确认发表</button></div>', '声明'),
            ]:
                await raw.set_content(markup)
                try:
                    await bridge.channels_feedback(page, False)
                except bridge.StopDelivery as exc:
                    assert expected in str(exc)
                else:
                    raise AssertionError("应停止并提示原因")
                if expected == '声明':
                    assert await raw.locator('button').count() == 1
            await check_channels_schedule(page, args)
            page = OfflinePage(raw, "creator.douyin.com")
            await raw.set_content('<div contenteditable>发布成功</div>')
            assert not await bridge.success_notice(page, "发布成功")
            await raw.set_content("""
            <button>发布图文</button>
            <input type="file" accept="image/jpeg,image/png" multiple onchange="document.querySelector('section').hidden=false">
            <section hidden>
              <input placeholder="请输入作品标题">
              <div role="textbox" contenteditable="true" style="min-height:24px"></div>
              <button id="send" onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('output').hidden=false">发 布</button>
              <output hidden>发布成功</output>
            </section>
            """)
            await asyncio.wait_for(bridge.prepare_douyin_note(page, note), 8)
            assert await raw.locator("input[placeholder]").input_value() == "标题"
            value = await raw.locator("[role=textbox]").inner_text()
            assert "这是图文正文 #美食 #门店" == " ".join(value.split()), repr(value)
            # 模拟多段内容、编辑器的零宽占位符，以及受控组件第一次吞掉输入的情况。
            long_note = ("门店" * 11 + "\n") * 42 + "欢迎大家今天来品尝新口味牛肉面"
            assert long_note.count("\n") == 42 and len(long_note) == 981
            editor = raw.locator("[role=textbox]")
            await editor.evaluate("""el=>{
                el.addEventListener("input", ()=>el.replaceChildren(), {once:true});
                el.addEventListener("blur", ()=>el.prepend(String.fromCharCode(8203)));
            }""")
            await asyncio.wait_for(bridge.fill_douyin_body(page, editor, long_note, ["牛肉面","新开业","门店号"]), 14)
            value = bridge.normalized(await bridge.editor_text(editor))
            assert value == bridge.normalized(long_note + " #牛肉面 #新开业 #门店号")
            await asyncio.wait_for(bridge.submit(page, "douyin"), 8)
            assert await raw.locator("#send").get_attribute("data-count") == "1"
            await raw.set_content('<button>发布图文</button><input type=file accept="image/*" multiple><span>图片上传失败</span>')
            try:
                await asyncio.wait_for(bridge.prepare_douyin_note(page, note), 5)
            except bridge.StopDelivery as exc:
                assert "未点击发布" in str(exc)
            else:
                raise AssertionError("上传失败时不应继续")
            print("离线抖音通过，同页表单、标题正文与话题、单次提交、配图失败停止")
        print("离线视频号通过，登录工作台判定、原生图文入口、多张配图、标题正文与回执")
        await browser.close()
        print("离线浏览器通过：短信请求、错误重试、实名弹窗、回执确认、单次提交")


if __name__ == "__main__":
    asyncio.run(check())
