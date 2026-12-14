"""从陇八味官网源文件提取通用模板骨架（一次性工具，可重复运行）。

用法：python tools/build_templates.py
"""
from __future__ import annotations

import re
from pathlib import Path

SOURCE = Path(r"D:\workspace\workbuddy\lbw\陇八味官网-新版\陇八味官网-新版")
TARGET = Path(__file__).resolve().parent.parent / "app" / "templates" / "generic-news"


def sub_once(pattern: str, repl: str, text: str, label: str) -> str:
    new, count = re.subn(pattern, repl, text, count=1, flags=re.S)
    if count != 1:
        raise RuntimeError(f"模板提取失败：{label} 匹配 {count} 次")
    return new


def build_list() -> str:
    html = (SOURCE / "news" / "index.html").read_text(encoding="utf-8")
    html = sub_once(r'<script type="application/ld\+json">.*?</script>',
                    '<script type="application/ld+json">{{JSONLD}}</script>', html, "列表页 JSON-LD")
    html = sub_once(r'<span class="news-count">.*?</span>',
                    '<span class="news-count">{{COUNT_LINE}}</span>', html, "列表页计数")
    html = sub_once(r'(<div class="news-grid">).*?(\s*<section class="media-band)',
                    r'\1\n{{CARDS}}\2', html, "列表页卡片区")
    return html


def build_detail() -> str:
    html = (SOURCE / "news" / "store-manager-award.html").read_text(encoding="utf-8")
    html = sub_once(r'<title>.*?</title>', '<title>{{PAGE_TITLE}}</title>', html, "详情页 title")
    html = sub_once(r'<meta name="description" content=".*?"/>',
                    '<meta name="description" content="{{DESCRIPTION}}"/>', html, "详情页 description")
    html = sub_once(r'<script type="application/ld\+json">.*?</script>',
                    '<script type="application/ld+json">{{JSONLD}}</script>', html, "详情页 JSON-LD")
    html = sub_once(r'<link rel="canonical" href=".*?"/>',
                    '<link rel="canonical" href="{{CANONICAL}}"/>', html, "详情页 canonical")
    html = sub_once(r'<meta property="og:url" content=".*?"/>',
                    '<meta property="og:url" content="{{CANONICAL}}"/>', html, "og:url")
    html = sub_once(r'<meta property="og:title" content=".*?"/>',
                    '<meta property="og:title" content="{{OG_TITLE}}"/>', html, "og:title")
    html = sub_once(r'(<div class="page-hero-copy">).*?(</div>\s*</div>\s*</section>)',
                    r'\1\n{{HERO}}\2', html, "详情页 hero")
    html = sub_once(r'<div class="article-meta">.*?</div>',
                    '<div class="article-meta">{{ARTICLE_META}}</div>', html, "详情页 meta")
    html = sub_once(r'(<div class="article-body">).*?(</div>\s*</article>)',
                    r'\1\n{{BODY}}\n      \2', html, "详情页正文")
    return html


def build_home() -> str:
    html = (SOURCE / "index.html").read_text(encoding="utf-8")
    html = sub_once(r'(<section class="section news-preview" id="news".*?<div class="news-grid">).*?(\s*<div class="news-preview-more">)',
                    r'\1\n{{HOME_CARDS}}\2', html, "首页资讯卡片区")
    return html


def main() -> None:
    TARGET.mkdir(parents=True, exist_ok=True)
    (TARGET / "news_list.html").write_text(build_list(), encoding="utf-8")
    (TARGET / "news_detail.html").write_text(build_detail(), encoding="utf-8")
    (TARGET / "home.html").write_text(build_home(), encoding="utf-8")
    for path in sorted(TARGET.glob("*.html")):
        print(f"{path.name}: {len(path.read_text(encoding='utf-8'))} chars")


if __name__ == "__main__":
    main()
