"""使用分发工具的解释器运行。仅本地模拟，不读取账号，不访问真实网站。"""
import asyncio
from pathlib import Path
import tempfile
from zipfile import ZipFile

import toutiao as tt


class LocalPage:
    url = tt.EDITOR

    def __init__(self, raw):
        self.raw = raw

    def __getattr__(self, key):
        return getattr(self.raw, key)


HTML = """
<textarea placeholder="请输入文章标题"></textarea>
<div class="ProseMirror" style="min-height:60px" contenteditable="true"
 onpaste="event.preventDefault();this.innerHTML=event.clipboardData.getData('text/html')"></div>
<input type="file" accept=".doc,.docx" onchange="
    document.querySelector('.ProseMirror').innerHTML='<p>图文正文</p><img src=&quot;https://test.invalid/image.png&quot;>';
    document.querySelector('textarea').value='测试标题'">
<button onclick="document.querySelector('#confirm').hidden=false">预览并发布</button>
<button id="confirm" hidden onclick="this.dataset.count=Number(this.dataset.count||0)+1;document.querySelector('[role=status]').innerText='已提交审核'">确认发布</button>
<span role="status"></span>
"""


async def check():
    async with tt.async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chromium", headless=True)
        ctx = await browser.new_context(offline=True)
        raw = await ctx.new_page()
        page = LocalPage(raw)
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            path = root / "article.html"
            img = root / ("a" * 32 + ".png")
            await raw.screenshot(path=img)
            await ctx.route("**/*", lambda route: route.fulfill(body=img.read_bytes(), content_type="image/png")
                            if route.request.url == "https://test.invalid/image.png" else route.abort())
            for with_image in (False, True):
                await raw.set_content(HTML)
                assert not await tt.workspace(page)
                await raw.locator(".ProseMirror").evaluate("""el=>el.innerHTML =
                  '<p><span class="syl-placeholder ProseMirror-widget" contenteditable="false">请输入正文</span><br></p>'""")
                path.write_text(f'<p>图文正文</p><img src="{img.name}">' if with_image else
                                "<p>文章<strong>小标题</strong></p><p>第二段</p>", encoding="utf-8")
                article = tt.Article(path)
                field, body = raw.locator("textarea"), raw.locator(".ProseMirror")
                await asyncio.wait_for(tt.import_article(page, article, "测试标题", field, body), 10)
                if with_image:
                    with ZipFile(path.with_suffix(".docx")) as doc:
                        assert any(name.startswith("word/media/") for name in doc.namelist())
                        assert "图文正文".encode() in doc.read("word/document.xml")
                else:
                    assert await body.locator("strong").inner_text() == "小标题"
                try:
                    await tt.import_article(page, article, "覆盖测试", field, body)
                except tt.ToutiaoError as exc:
                    assert "未覆盖" in str(exc)
                else:
                    raise AssertionError("已有文章不能覆盖")
                await tt.submit_article(page, "测试标题")
                assert await raw.locator("#confirm").get_attribute("data-count") == "1"
            for content in ("<p>请输入正文</p>", '<img src="https://test.invalid/image.png">', "<p>已有正文</p>"):
                await raw.set_content(HTML)
                await body.evaluate("(el,v)=>el.innerHTML=v", content)
                try:
                    await tt.ensure_empty(field, body)
                except tt.ToutiaoError as exc:
                    assert "未覆盖" in str(exc)
                else:
                    raise AssertionError("真实内容必须保留")
            path.write_text('<p>正文</p><img src="../private.png">')
            try:
                tt.Article(path)
            except tt.ToutiaoError:
                pass
            else:
                raise AssertionError("图片路径必须校验")
            await raw.set_content(HTML + '<div role="alert">请选择封面</div>')
            try:
                await tt.submit_article(page, "测试标题")
            except tt.ToutiaoError as exc:
                assert "封面" in str(exc)
            else:
                raise AssertionError("未满足封面要求不能发表")
            assert not await raw.locator("#confirm").get_attribute("data-count")
        await browser.close()
        print("通过：头条号富文本、带图文档、保护现有草稿、单次提交、封面提示与图片路径校验")


if __name__ == "__main__":
    asyncio.run(check())
