"""品牌资讯模块全量重渲染。

模板取自陇八味官网骨架，只替换可变区域；卡片与 JSON-LD ItemList 同源同数。
"""
from __future__ import annotations

import html
import json
import re
from datetime import datetime
from pathlib import Path

from app.config import settings
from app.services.article_format import faq_entities


TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates" / "generic-news"


def _date_parts(value: datetime | None) -> tuple[str, str]:
    d = value or datetime.utcnow()
    return d.strftime("%Y-%m-%d"), f"{d.year}年{d.month}月{d.day}日"


def site_brand(site, root: Path | None) -> dict:
    # 只接受调用方校验后的 Path，绝不从租户填写的 JSON 读取文件路径。
    data = dict(site.brand_json or {})
    data.update(site_name=site.site_name, brand_name=site.site_name,
                site_url=site.site_url or site.domain or "", _root=root)
    return data


def _brand_text(text: str, brand: dict) -> str:
    name = html.escape(str(brand.get("brand_name") or brand.get("site_name") or "品牌官网"))
    root = brand.get("_root")
    page = ""
    if isinstance(root, Path):
        index = root / "news/index.html"
        if index.is_file() and index.resolve().is_relative_to(root.resolve()):
            page = index.read_text(encoding="utf-8")
    # 详情和列表在同一目录，可直接复用导航、电话、备案信息和相对链接。
    for tag, fallback in (
        ("header", f'<header class="site-header"><div class="wrap nav-inner"><a href="../index.html">{name}</a></div></header>'),
        ("footer", f'<footer class="site-footer"><div class="wrap">{name}</div></footer>'),
    ):
        pattern = re.compile(rf"<{tag}\b.*?</{tag}>", re.S | re.I)
        match = pattern.search(page)
        text = pattern.sub(lambda _: match[0] if match else fallback, text, count=1)
    return text


def _card(article: dict, base_prefix: str, no_media_class: str = " no-media", href_prefix: str = "") -> str:
    iso, cn = _date_parts(article["publish_date"])
    title = html.escape(article["title"] or "")
    summary = html.escape(article["summary"] or "")
    cat = html.escape(article["category"] or "品牌动态")
    cover = article.get("cover_file")
    media = ""
    css = no_media_class
    if cover:
        src = f"{href_prefix}{cover}" if cover.startswith("images/") else f"{base_prefix}assets/{cover}"
        media = (
            f'<div class="news-card-media"><img src="{html.escape(src)}" '
            f'alt="{title}" loading="lazy"/></div>'
        )
        css = ""
    return (
        f'<a class="news-card reveal{css}" href="{href_prefix}{article["slug"]}.html">\n'
        f'        {media}\n'
        f'        <div class="news-card-body">\n'
        f'          <div class="news-card-meta"><span class="news-cat">{cat}</span>'
        f'<time datetime="{iso}">{cn}</time></div>\n'
        f'          <h3>{title}</h3><p>{summary}</p><span class="news-more">阅读全文 →</span>\n'
        f'        </div>\n'
        f'      </a>'
    )


def _domain(brand: dict) -> str:
    return (brand.get("site_url") or brand.get("domain") or "").rstrip("/")


def _list_jsonld(articles: list[dict], brand: dict) -> str:
    site = _domain(brand)
    items = [
        {
            "@type": "ListItem",
            "position": i,
            "item": {
                "@type": "Article",
                "@id": f"{site}/news/{a['slug']}#article",
                "headline": a["title"],
                "url": f"{site}/news/{a['slug']}.html",
                "datePublished": _date_parts(a["publish_date"])[0],
            },
        }
        for i, a in enumerate(articles, 1)
    ]
    graph = [
        {"@type": "WebPage", "@id": f"{site}/news/#webpage", "url": f"{site}/news/",
         "name": f"品牌资讯 · {brand.get('site_name', '品牌官网')}", "inLanguage": "zh-CN"},
        {"@type": "ItemList", "@id": f"{site}/news/#newslist", "name": f"{brand.get('brand_name', '品牌')}品牌资讯",
         "numberOfItems": len(items), "itemListOrder": "https://schema.org/ItemListOrderDescending",
         "itemListElement": items},
    ]
    return json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, indent=2).replace("<", "\\u003c")


def _detail_jsonld(article: dict, brand: dict) -> str:
    site = _domain(brand)
    slug = article["slug"]
    iso = _date_parts(article["publish_date"])[0]
    graph = [
        {"@type": "WebPage", "@id": f"{site}/news/{slug}#webpage", "url": f"{site}/news/{slug}.html",
         "name": article["title"], "datePublished": iso, "dateModified": iso, "inLanguage": "zh-CN"},
        {"@type": "BreadcrumbList", "@id": f"{site}/news/{slug}#breadcrumb", "itemListElement": [
            {"@type": "ListItem", "position": 1, "name": "首页", "item": f"{site}/"},
            {"@type": "ListItem", "position": 2, "name": "品牌资讯", "item": f"{site}/news/"},
            {"@type": "ListItem", "position": 3, "name": article["title"],
             "item": f"{site}/news/{slug}.html"},
        ]},
        {"@type": "Article", "@id": f"{site}/news/{slug}#article", "headline": article["title"],
         "description": article.get("summary") or "", "datePublished": iso, "dateModified": iso,
         "articleSection": article["category"], "inLanguage": "zh-CN",
         "mainEntityOfPage": {"@id": f"{site}/news/{slug}#webpage"}},
    ]
    questions = faq_entities(article.get("body_html") or "")
    if questions:
        graph.append({"@type": "FAQPage", "@id": f"{site}/news/{slug}#faq", "mainEntity": questions})
    return json.dumps({"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False, indent=2).replace("<", "\\u003c")


def render_detail_html(article: dict, brand: dict) -> str:
    """渲染单篇详情页 HTML；写入官网源文件与生成静态包共用同一套模板。"""
    tpl_detail = (TEMPLATE_DIR / "news_detail.html").read_text(encoding="utf-8")
    iso, cn = _date_parts(article["publish_date"])
    title = html.escape(article["title"])
    summary = html.escape(article.get("summary") or "")
    hero = (
        f'    <div class="eyebrow">Brand News · {html.escape(article["category"])}</div>\n'
        f'    <h1>{title}</h1>\n'
        f'    <p>{summary}</p>\n'
        f'    <div class="crumb"><a href="../index.html">首页</a> / '
        f'<a href="index.html">品牌资讯</a> / {iso}</div>'
    )
    detail = _brand_text(tpl_detail, brand).replace("{{PAGE_TITLE}}", f"{title} · 品牌资讯")
    detail = detail.replace("{{DESCRIPTION}}", html.escape(article.get("summary") or article["title"], quote=True))
    detail = detail.replace("{{JSONLD}}", _detail_jsonld(article, brand))
    site = _domain(brand)
    detail = detail.replace("{{CANONICAL}}", f"{site}/news/{article['slug']}.html")
    detail = detail.replace("{{OG_TITLE}}", html.escape(article["title"], quote=True))
    detail = detail.replace("{{HERO}}", hero)
    detail = detail.replace(
        "{{ARTICLE_META}}",
        f'<span class="article-cat">{html.escape(article["category"])}</span>'
        f'<time datetime="{iso}">{cn}</time><span>品牌资讯</span>',
    )
    detail = detail.replace("{{BODY}}", article.get("body_html") or "")
    return detail


def _update_list_schema(page: str, schema: str) -> str:
    """保留官网已有的品牌、主体、面包屑等信息，仅同步资讯条目。"""
    def update(match: re.Match) -> str:
        data = json.loads(match[1])
        nodes = data if isinstance(data, list) else data.get("@graph", [data])
        for node in nodes:
            if node.get("@type") == "BreadcrumbList":
                # 旧列表曾把第一篇资讯误插到面包屑里，导致下架后仍能检索到详情地址。
                crumbs = [entry for entry in node.get("itemListElement", [])
                          if not re.search(r"/news/[^/]+\.html$", entry.get("url", ""))]
                for position, entry in enumerate(crumbs, 1):
                    entry["position"] = position
                node["itemListElement"] = crumbs
        for node in nodes:
            if node.get("@type") == "ItemList":
                latest = json.loads(schema)["@graph"][-1]
                node.update(numberOfItems=latest["numberOfItems"], itemListElement=latest["itemListElement"])
                encoded = json.dumps(data, ensure_ascii=False, indent=2).replace("<", "\\u003c")
                return f'<script type="application/ld+json">{encoded}</script>'
        return match[0]

    return re.sub(r'<script type="application/ld\+json">(.*?)</script>', update, page, flags=re.S)


def _site_index(path: Path, slot: str, fallback: str) -> str:
    """使用站点当前页面，只替换资讯卡片、计数和列表结构化数据。"""
    if not path.is_file():
        if settings.production:
            raise ValueError(f"官网页面缺少兼容的资讯区域：{path.name}")
        return fallback
    page = path.read_text(encoding="utf-8")
    grid = re.search(r'<div class="news-grid">\s*(?:<a class="news-card\b[^>]*>(?:(?!</a>).)*</a>\s*)*(?=</div>)', page, re.S)
    if not grid:
        if 'class="news-grid"' in page:
            raise ValueError(f"无法识别官网资讯卡片结构：{path.name}")
        if settings.production:
            raise ValueError(f"官网页面缺少兼容的资讯区域：{path.name}")
        return fallback
    page = page[:grid.start()] + '<div class="news-grid">\n' + slot + '\n' + page[grid.end():]
    if slot == "{{CARDS}}":
        page = re.sub(r'<span class="news-count">.*?</span>', '<span class="news-count">{{COUNT_LINE}}</span>', page, count=1)
    return page


def render_package(articles: list[dict], brand: dict, out_dir: Path, source_root: Path | None = None) -> int:
    """生成完整静态包，返回文件数。articles 需按发布时间倒序。"""
    tpl_list = (TEMPLATE_DIR / "news_list.html").read_text(encoding="utf-8")
    tpl_home = (TEMPLATE_DIR / "home.html").read_text(encoding="utf-8")

    if settings.production and not source_root:
        raise ValueError("请先接入官网工作目录")
    if not settings.production:
        tpl_list = _brand_text(tpl_list, brand)
        tpl_home = _brand_text(tpl_home, brand)
    if source_root:
        tpl_list = _site_index(source_root / "news/index.html", "{{CARDS}}", tpl_list)
        tpl_home = _site_index(source_root / "index.html", "{{HOME_CARDS}}", tpl_home)
    cards = "\n".join(_card(a, "../") for a in articles)
    schema = _list_jsonld(articles, brand)
    if "{{JSONLD}}" in tpl_list:
        list_html = tpl_list.replace("{{JSONLD}}", schema)
    else:
        list_html = _update_list_schema(tpl_list, schema)
    list_html = list_html.replace("{{COUNT_LINE}}", f"共 {len(articles)} 篇 · 倒序排列")
    list_html = list_html.replace("{{CARDS}}", cards)

    home_cards = "\n".join(_card(a, "", "", href_prefix="news/") for a in articles[:3])
    home_html = tpl_home.replace("{{HOME_CARDS}}", home_cards)

    news_dir = out_dir / "news"
    news_dir.mkdir(parents=True, exist_ok=True)
    (news_dir / "index.html").write_text(list_html, encoding="utf-8")
    (out_dir / "index.html").write_text(home_html, encoding="utf-8")

    for article in articles:
        if article.get("skip_detail"):
            continue
        (news_dir / f"{article['slug']}.html").write_text(
            article.get("detail_html") or render_detail_html(article, brand), encoding="utf-8"
        )

    return sum(1 for p in out_dir.rglob("*") if p.is_file())


def article_dict(article) -> dict:
    """ORM 对象转渲染所需字典。"""
    return {
        "slug": article.slug,
        "title": article.title,
        "category": article.category,
        "summary": article.summary or "",
        "cover_file": Path(article.cover_key).name if article.cover_key else None,
        "publish_date": article.publish_date,
        "body_html": article.body_html or "",
    }
