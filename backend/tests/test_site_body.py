"""官网正文固定模板渲染 + 官网样式预览接口测试。"""
from __future__ import annotations

from conftest import TEST_PASSWORD

import re

from fastapi.testclient import TestClient

from app.main import app
from app.services.content import materialize_body_images, render_site_body
from app.services.sitemap_sync import sync_sitemap
from tools.seed import main as seed


# ---------------------------------------------------------------------------
# render_site_body：粘贴内容 → 官网规范结构
# ---------------------------------------------------------------------------

def test_single_newlines_become_paragraphs():
    """Vditor 所见即所得粘贴纯文本输出单 \\n，须按段落拆开，不能挤成一段。"""
    raw = (
        "陇八味·合肥首店 12月12日盛大试营业\n"
        "合肥你好，我们来了\n"
        "初冬的庐州街头，一碗热气腾腾的兰州牛肉面如约而至。\n"
        "从甘肃到合肥，一碗面的奔赴\n"
        "这一次，我们把店开到了合肥。"
    )
    html = render_site_body(raw)
    assert html.count("<p") == 5, html
    assert 'class="article-lead"' in html
    assert "<p>合肥你好，我们来了</p>" in html


def test_normalize_keeps_lists_and_code():
    """换行规范化不得破坏列表、标题、代码块等已有 Markdown 结构。"""
    raw = (
        "## 章节标题\n正文第一段\n正文第二段\n"
        "- 列表一\n- 列表二\n"
        "```\n代码行1\n代码行2\n```"
    )
    html = render_site_body(raw)
    assert html.count("<h2") == 1
    assert "<ul>" in html and html.count("<li>") == 2
    assert "<pre>" in html and "<code>" in html


def test_slogan_and_lead():
    md = "陇八味兰州牛肉面 2026年11月16日\n\n导语：核心事实先行。\n\n正文段落。\n"
    html = render_site_body(md)
    assert '<p class="article-slogan">陇八味兰州牛肉面 2026年11月16日</p>' in html
    assert '<p class="article-lead">导语：核心事实先行。</p>' in html
    assert "<p>正文段落。</p>" in html


def test_headings_map_to_site_classes():
    md = "# 一级标题当章节\n\n## 二级标题当章节\n\n### 小标题\n\n#### 四级保持原样\n\n正文\n"
    html = render_site_body(md)
    assert '<h1 class="article-heading">一级标题当章节</h1>' in html
    assert '<h2 class="statement-h2">二级标题当章节</h2>' in html
    assert '<h3 class="article-subhead">小标题</h3>' in html
    assert "<h4>四级保持原样</h4>" in html


def test_image_grouping():
    md = "导语\n\n![图一](images/12/12_01.jpg)\n\n![图二](images/12/12_02.jpg)\n\n![图三](https://cdn.example.com/x.png)\n"
    html = render_site_body(md)
    assert '<div class="news-photo-grid"><div class="news-photo-grid-inner">' in html
    assert html.count('<figure class="news-photo">') == 3
    assert '<figure class="news-photo"><img src="images/12/12_01.jpg" alt="图一"></figure>' in html
    # 图片不残留 p 包裹
    assert "<p><img" not in html


def test_single_image_and_back_button():
    md = "导语\n\n![单图](https://example.com/a.jpg)\n"
    html = render_site_body(md)
    assert '<figure class="news-photo"><img src="https://example.com/a.jpg" alt="单图"></figure>' in html
    assert "news-photo-grid" not in html
    assert html.rstrip().endswith('<span class="arw">→</span></a></div>')


def test_date_only_first_line_also_becomes_slogan():
    md = "2026-11-16\n\n导语在这里。\n"
    html = render_site_body(md)
    assert '<p class="article-slogan">2026-11-16</p>' in html
    assert '<p class="article-lead">导语在这里。</p>' in html


def test_sanitized_and_official_markup_respected():
    md = (
        '<p class="article-lead">已带样式的导语</p>\n\n'
        "<script>alert(1)</script>\n\n"
        "普通正文段落。\n\n"
        '<h2 class="statement-h2">已带样式的标题</h2>\n'
    )
    html = render_site_body(md)
    assert "<script>" not in html
    # 已带官网样式的块原样保留，不重复加壳
    assert html.count('class="article-lead"') == 1
    assert html.count('class="statement-h2"') == 1
    assert "<p>普通正文段落。</p>" in html


def test_lead_not_assigned_after_heading():
    md = "## 章节在前\n\n正文跟在标题后，不应再当导语。\n"
    html = render_site_body(md)
    assert 'class="article-lead"' not in html
    assert "<p>正文跟在标题后，不应再当导语。</p>" in html


def test_materialize_body_images(tmp_path):
    """编辑器上传的 /files/<key> 图片在打包时落地 news/images/ 并改写 src。"""
    class FakeStorage:
        def read(self, key):
            if key == "covers/1/pasted.png":
                return b"PNGDATA"
            raise FileNotFoundError(key)

    images = tmp_path / "news" / "images"
    html = (
        '<figure class="news-photo"><img src="/files/covers/1/pasted.png" alt="粘贴图"></figure>'
        '<figure class="news-photo"><img src="https://cdn.example.com/x.jpg" alt="外链"></figure>'
        '<figure class="news-photo"><img src="/files/covers/1/missing.png" alt="缺图"></figure>'
    )
    out = materialize_body_images(html, images, FakeStorage())
    assert "images/inline-" in out and out.count("images/inline-") == 1
    assert 'src="https://cdn.example.com/x.jpg"' in out  # 外链不动
    assert "/files/covers/1/missing.png" in out  # 缺图保留原样，不阻断
    files = list(images.glob("inline-*.png"))
    assert len(files) == 1 and files[0].read_bytes() == b"PNGDATA"
    # 详情页在 news/ 下、图片在 news/images/ 下，默认 src="images/inline-..."
    assert 'src="images/inline-' in out


# ---------------------------------------------------------------------------
# sitemap 同步：只换 news 区块，全站其余 URL 原样保留
# ---------------------------------------------------------------------------

def test_sync_sitemap_keeps_site_urls_and_replaces_news(tmp_path):
    from datetime import datetime

    src = tmp_path / "source"
    src.mkdir()
    (src / "sitemap.xml").write_text(
        '<?xml version="1.0"?>\n<urlset>\n'
        '  <url><loc>https://dstx-lbw.com/</loc></url>\n'
        '  <url><loc>https://dstx-lbw.com/stores/store-01.html</loc></url>\n'
        '  <url><loc>https://dstx-lbw.com/news/</loc></url>\n'
        '  <url><loc>https://old.example.com/news/gone.html</loc></url>\n'
        '</urlset>\n',
        encoding="utf-8",
    )
    out = tmp_path / "out"
    out.mkdir()
    articles = [
        {"slug": "hefei-store", "publish_date": datetime(2026, 12, 11)},
        {"slug": "new-article", "publish_date": datetime(2026, 12, 12)},
    ]
    ok = sync_sitemap(src, articles, {"domain": "https://dstx-lbw.com"}, out)
    assert ok is True
    result = (out / "sitemap.xml").read_text(encoding="utf-8")
    # 全站与 news 目录页保留
    assert "https://dstx-lbw.com/stores/store-01.html" in result
    assert "https://dstx-lbw.com/news/</loc>" in result  # news 目录页保留
    # 旧 news 详情页（含旧域名）被清除，新文章按域名+日期写入
    assert "gone.html" not in result
    assert "https://dstx-lbw.com/news/hefei-store.html" in result
    assert "https://dstx-lbw.com/news/new-article.html" in result
    assert "<lastmod>2026-12-12</lastmod>" in result
    # XML 可解析
    import xml.etree.ElementTree as ET
    ET.fromstring(result)


def test_sync_sitemap_missing_source_returns_false(tmp_path):
    out = tmp_path / "out"
    out.mkdir()
    assert sync_sitemap(tmp_path / "nope", [], {}, out) is False
    assert not (out / "sitemap.xml").exists()


# ---------------------------------------------------------------------------
# 预览接口：POST /api/articles/preview + GET /api/articles/preview-file
# ---------------------------------------------------------------------------

def test_preview_endpoint_and_file_service():
    seed()
    with TestClient(app) as client:
        login = client.post("/api/auth/login", json={"account": "admin", "password": TEST_PASSWORD})
        assert login.status_code == 200, login.text
        token = login.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}", "X-Tenant-Id": "1"}

        res = client.post("/api/articles/preview", headers=headers, json={
            "title": "预览测试：官网样式",
            "body_md": "陇八味兰州牛肉面 2026年12月11日\n\n导语正文。\n\n### 小标题\n\n小标题正文。\n\n![图](images/12/12_01.jpg)\n",
            "category": "品牌动态",
        })
        assert res.status_code == 200, res.text
        html = res.json()["html"]
        # 完整详情页：官网骨架 + 结构化正文
        assert "<!DOCTYPE html>" in html
        assert "预览测试：官网样式" in html
        assert '<h3 class="article-subhead">小标题</h3>' in html
        assert '<p class="article-lead">导语正文。</p>' in html
        assert "news-photo-grid" in html
        # 资源改写为带令牌的预览接口（quote 不编码「.」，点号保持原样）
        assert re.search(r'href="/api/articles/preview-file\?path=css%2Fstyle\.css', html)
        assert re.search(r'src="/api/articles/preview-file\?path=news%2Fimages%2F12%2F12_01\.jpg', html)
        # 站内链接置 #
        assert 'href="#"' in html

        # preview-file 能取到官网样式表；带 ../ 与越界路径被拒绝
        css = client.get("/api/articles/preview-file",
                         params={"path": "css/style.css", "t": token, "tid": 1})
        assert css.status_code == 200 and "text/css" in css.headers["content-type"]
        bad = client.get("/api/articles/preview-file",
                         params={"path": "../backend/.env", "t": token, "tid": 1})
        assert bad.status_code == 400
        anon = client.get("/api/articles/preview-file",
                          params={"path": "css/style.css", "t": "fake", "tid": 1})
        assert anon.status_code == 401


def test_pasted_images_and_text_roundtrip():
    from app.services.content import make_summary
    from app.services.news_source import html_to_markdown

    body = render_site_body("![](/files/covers/1/a.png)![](/files/covers/1/b.png)\n图片后的导语。\n\n## 第二段")
    assert body.count('<figure class="news-photo">') == 2
    assert body.index('news-photo-grid') < body.index('article-lead')
    assert make_summary(body) == "图片后的导语。 第二段"
    markdown = html_to_markdown(body)
    assert "返回资讯列表" not in markdown
    again = render_site_body(markdown)
    assert again.count("<img ") == 2 and again.count("返回资讯列表") == 1
    legacy = render_site_body("[Clipboard_Screenshot.png](/files/covers/1/a.png)正文")
    assert '<img src="/files/covers/1/a.png"' in legacy
    assert make_summary(legacy) == "正文"


def test_preview_uses_scoped_asset_url_and_safe_title():
    seed()
    with TestClient(app) as client:
        token = client.post("/api/auth/login", json={"account": "admin", "password": TEST_PASSWORD}).json()["access_token"]
        result = client.post("/api/articles/preview", headers={"Authorization": f"Bearer {token}"},
                             json={"title": "门店</title><script>bad()</script>", "body_md": "导语"})
        assert result.status_code == 200
        doc = result.json()["html"]
        assert token not in doc and "<script" not in doc
        assert "<p>导语</p>" in doc
        asset = re.search(r'href="(/api/articles/preview-file[^"]+)"', doc).group(1)
        assert client.get(asset).status_code == 200
        assert client.get(asset.replace("tid=1", "tid=2")).status_code == 403
