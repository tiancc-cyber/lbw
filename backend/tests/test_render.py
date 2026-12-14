"""全量重渲染测试：卡片与 JSON-LD 同源同数。"""
from __future__ import annotations

from datetime import datetime

from app.services import renderer


def _articles():
    return [
        {"slug": "news-one-a1b2", "title": "第一条资讯", "category": "品牌动态",
         "summary": "摘要一", "cover_file": None, "publish_date": datetime(2026, 11, 20),
         "body_html": "<p>正文一</p>"},
        {"slug": "news-two-c3d4", "title": "第二条资讯", "category": "公益行动",
         "summary": "摘要二", "cover_file": "cover.webp", "publish_date": datetime(2026, 11, 21),
         "body_html": "<p>正文二</p>"},
    ]


def test_render_package(tmp_path):
    brand = {"brand_name": "测试品牌", "site_name": "测试品牌官网", "domain": "https://example.com"}
    count = renderer.render_package(_articles(), brand, tmp_path)

    assert count >= 4
    list_html = (tmp_path / "news" / "index.html").read_text(encoding="utf-8")
    assert "共 2 篇" in list_html
    assert list_html.count("news-card reveal") == 2
    assert '"numberOfItems": 2' in list_html
    assert "news-one-a1b2.html" in list_html
    assert "no-media" in list_html

    detail = (tmp_path / "news" / "news-one-a1b2.html").read_text(encoding="utf-8")
    assert "第一条资讯" in detail
    assert "<p>正文一</p>" in detail
    assert '"@type": "Article"' in detail
    assert "https://example.com/news/news-one-a1b2.html" in detail

    home = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert home.count('href="news/news-') == 2
    assert "{{" not in home


def test_offline_cleans_legacy_breadcrumb_and_keeps_brand(tmp_path):
    source = tmp_path / "source"
    (source / "news").mkdir(parents=True)
    (source / "news/index.html").write_text(
        '<script type="application/ld+json">[{"@type":"Brand","name":"品牌"},'
        '{"@type":"BreadcrumbList","itemListElement":[{"url":"/news/old.html"},{"name":"首页"}]},'
        '{"@type":"ItemList","itemListElement":[{"url":"/news/old.html"}]}]</script>'
        '<div class="news-grid"><a class="news-card reveal" href="old.html">旧资讯</a></div>',
        encoding="utf-8",
    )
    renderer.render_package(_articles(), {}, tmp_path / "out", source)
    page = (tmp_path / "out/news/index.html").read_text(encoding="utf-8")
    assert "old.html" not in page and "Brand" in page
    assert '"numberOfItems": 2' in page and '"position": 1' in page
