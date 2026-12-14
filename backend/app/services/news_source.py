"""官网 news 目录为资讯正文真源：只解析文件，不把正文复制进数据库。

- scan_site_articles：现场扫描 index 卡片与独立详情页，产出渲染/导入所需元数据与正文；
- read_article_body：按需读取单篇源文件正文（编辑时用）；
- write_article_detail：把后台草稿渲染成官网详情页 HTML 写回源文件。
"""
from __future__ import annotations

import html as html_mod
import re
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from tempfile import NamedTemporaryFile

from bs4 import BeautifulSoup
from markdownify import markdownify

from ..config import settings
from . import renderer

VOID_TAGS = {"br", "img", "hr", "input", "meta", "link", "source", "wbr"}
_SAFE_SLUG = re.compile(r"[^A-Za-z0-9_-]")


def safe_slug(value: str) -> str:
    """详情页文件名只允许安全字符，杜绝从 index.html 注入路径。"""
    return _SAFE_SLUG.sub("", value or "")


class _CardParser(HTMLParser):
    """从 news/index.html 提取 news-card 的标题/分类/日期/摘要/封面。"""

    def __init__(self) -> None:
        super().__init__()
        self.cards: list[dict] = []
        self._current: dict | None = None
        self._capture: str | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        a = dict(attrs)
        classes = (a.get("class") or "").split()
        if tag == "a" and "news-card" in classes:
            if self._current is not None:
                # 部分旧卡片缺少 </a>，浏览器遇到下一个链接时会自动闭合。
                self.handle_endtag("a")
            href = a.get("href") or ""
            self._current = {
                "slug": safe_slug(href.rsplit("/", 1)[-1].removesuffix(".html")),
                "href": href,
                "category": "",
                "date": "",
                "title": "",
                "summary": "",
                "cover": None,
            }
            return
        if self._current is None:
            return
        if "news-cat" in classes:
            self._capture = "category"
        elif tag == "time":
            self._current["date"] = a.get("datetime") or ""
            self._capture = "date"
        elif tag == "h3":
            self._capture = "title"
        elif tag == "p" and not self._current["summary"]:
            self._capture = "summary"
        elif tag == "img" and not self._current["cover"]:
            src = a.get("src") or ""
            self._current["cover"] = src.rsplit("/", 1)[-1] or None

    def handle_data(self, data: str) -> None:
        if self._current is not None and self._capture in ("category", "title", "summary"):
            self._current[self._capture] += data

    def handle_endtag(self, tag: str) -> None:
        if self._capture == "category" and tag == "span":
            self._capture = None
        elif self._capture == "title" and tag == "h3":
            self._capture = None
        elif self._capture == "summary" and tag == "p":
            self._capture = None
        elif self._capture == "date":
            self._capture = None
        if tag == "a" and self._current is not None:
            if self._current["title"] and self._current["slug"]:
                self.cards.append(self._current)
            self._current = None
            self._capture = None


class _BodyParser(HTMLParser):
    """提取 div.article-body 内部的原始 HTML，按 div 深度判断结束。"""

    def __init__(self) -> None:
        super().__init__()
        self.parts: list[str] = []
        self.depth = 0
        self.capturing = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if not self.capturing:
            if tag == "div" and "article-body" in (dict(attrs).get("class") or "").split():
                self.capturing = True
                self.depth = 1
            return
        if tag not in VOID_TAGS:
            self.depth += 1
        self.parts.append(self.get_starttag_text() or f"<{tag}>")

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self.capturing:
            self.parts.append(self.get_starttag_text() or "")

    def handle_endtag(self, tag: str) -> None:
        if not self.capturing:
            return
        if tag not in VOID_TAGS:
            self.depth -= 1
        if self.depth <= 0:
            self.capturing = False
            return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data: str) -> None:
        if self.capturing:
            self.parts.append(html_mod.escape(data, quote=False))

    def result(self) -> str:
        return "".join(self.parts).strip()


def html_to_markdown(fragment: str) -> str:
    """从可编辑内容生成 Markdown，移除模板自动添加的返回按钮。"""
    soup = BeautifulSoup(fragment, "html.parser")
    for link in soup.select('.statement-links a[href="index.html"]'):
        link.decompose()
    for image in soup.select("a > img"):
        if image.parent.get("href") == image.get("src"):
            image.parent.unwrap()
    for node in soup.select("figure, .chapter-number, .statement-links"):
        node.insert_before("\n\n")
        node.insert_after("\n\n")
    return markdownify(str(soup), heading_style="ATX", bullets="-", wrap=False).strip()


def parse_date(value: str) -> datetime | None:
    try:
        return datetime.strptime(value.strip(), "%Y-%m-%d")
    except (ValueError, AttributeError):
        return None


def detail_meta(text: str) -> dict:
    """从详情页自身补全未出现在列表卡片里的文章元数据。"""

    def pick(pattern: str, flags: int = re.S) -> str:
        match = re.search(pattern, text, flags)
        return html_mod.unescape(match.group(1)).strip() if match else ""

    summary = pick(r'<meta\s+name="description"\s+content="([^"]*)"', re.I)
    # 原站 description 尾部常拼「XX品牌资讯」，按租户品牌名泛化去掉
    summary = re.split(r"\s+[\u4e00-\u9fa5A-Za-z0-9]{1,20}品牌资讯\s*$", summary)[0].strip()
    return {
        "title": pick(r"<h1[^>]*>(.*?)</h1>"),
        "category": pick(r'<span class="article-cat">(.*?)</span>') or "品牌动态",
        "date": pick(r'<time[^>]+datetime="([^"]+)"'),
        "summary": summary,
    }


def _detail_file(root: Path, slug: str) -> Path:
    return root / "news" / f"{slug}.html"


def _body_from_file(path: Path) -> str:
    parser = _BodyParser()
    parser.feed(path.read_text(encoding="utf-8", errors="replace"))
    return parser.result()


def scan_site_articles(root: Path) -> list[dict]:
    """扫描官网 news 目录，返回资讯元数据 + 正文（正文不写库）。"""
    index = root / "news" / "index.html"
    if not index.is_file():
        raise ValueError(f"未找到官网资讯列表：{index}")

    parser = _CardParser()
    parser.feed(index.read_text(encoding="utf-8", errors="replace"))
    cards = parser.cards

    # 列表卡片之外还存在独立详情页（后台写稿写入的就是这种），一并纳入
    known = {c["slug"] for c in cards}
    for detail_path in sorted((root / "news").glob("*.html")):
        slug = detail_path.stem
        if slug == "index" or slug in known:
            continue
        text = detail_path.read_text(encoding="utf-8", errors="replace")
        if "article-body" not in text:
            continue  # 跳转/占位页，不是资讯
        meta = detail_meta(text)
        if not meta["title"]:
            continue
        cards.append({
            "slug": slug, "href": f"{slug}.html",
            "category": meta["category"], "date": meta["date"],
            "title": meta["title"], "summary": meta["summary"], "cover": None,
        })

    result: list[dict] = []
    for card in cards:
        slug = card["slug"]
        detail_path = _detail_file(root, slug)
        body_html = _body_from_file(detail_path) if detail_path.is_file() else ""
        body_md = html_to_markdown(body_html) or card["summary"] or card["title"]
        result.append({
            "slug": slug,
            "title": html_mod.unescape(card["title"]).strip() or slug,
            "category": html_mod.unescape(card["category"]).strip() or "品牌动态",
            "summary": html_mod.unescape(card["summary"]).strip() or None,
            "cover": card["cover"],
            "publish_date": parse_date(card["date"]),
            "body_html": body_html,
            "body_md": body_md,
            "source_file": f"news/{slug}.html",
        })
    return result


def archive_root(article) -> Path:
    """非公开稿件按租户和资讯 ID 隔离，保留原有的 news/ 相对路径。"""
    return settings.path(settings.news_archive_dir) / str(article.tenant_id) / str(article.id)


def article_root(site_root: Path, article) -> Path:
    """兼容旧版下架后仍在官网目录中的详情文件。"""
    if article.status in (2, 4) and article.source_file:
        archive = archive_root(article)
        if (archive / article.source_file).is_file() and (
            article.status == 4 or not (site_root / article.source_file).is_file()
        ):
            return archive
    return site_root


def read_article_body(root: Path, source_file: str | None) -> tuple[str, str]:
    """按 source_file 读回正文；返回 (body_html, body_md)。路径越界时返回空。"""
    if not source_file:
        return "", ""
    rel = Path(source_file)
    if rel.is_absolute() or ".." in rel.parts or rel.suffix.lower() != ".html":
        return "", ""
    path = (root / rel).resolve()
    if not path.is_relative_to(root.resolve()) or not path.is_file():
        return "", ""
    body_html = _body_from_file(path)
    body_md = html_to_markdown(body_html) if body_html else ""
    return body_html, body_md


def write_article_detail(root: Path, article: dict, brand: dict) -> Path:
    """把后台草稿渲染成官网详情页，写入 news/{slug}.html。"""
    slug = safe_slug(article.get("slug", ""))
    if not slug or slug == "index" or slug != article["slug"]:
        raise ValueError("资讯 slug 不合法，无法写入官网文件")
    news_dir = root / "news"
    news_dir.mkdir(parents=True, exist_ok=True)
    path = news_dir / f"{slug}.html"
    with NamedTemporaryFile("w", dir=news_dir, encoding="utf-8", delete=False) as tmp:
        tmp.write(renderer.render_detail_html(article, brand))
    temp = Path(tmp.name)
    temp.chmod(0o644)
    temp.replace(path)
    return path
