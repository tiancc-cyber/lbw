"""正文渲染、HTML 净化、slug 生成、官网资讯正文固定模板。"""
from __future__ import annotations

import hashlib
import html as html_mod
import re
import secrets
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

import bleach
from bs4 import BeautifulSoup, Tag
from bleach.css_sanitizer import CSSSanitizer
from markdown_it import MarkdownIt

from app.services.article_format import format_article, protect_numbered_heading, starts_section

ALLOWED_TAGS = [
    "p", "br", "hr", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "b", "em", "i", "u", "s", "span", "div",
    "ul", "ol", "li", "blockquote", "a", "img",
    "table", "thead", "tbody", "tfoot", "tr", "th", "td",
    "code", "pre", "figure", "figcaption", "time",
]
ALLOWED_ATTRS = {
    "*": ["style", "class"],
    "ol": ["start"],
    "a": ["href", "title", "target", "rel", "style", "class"],
    "img": ["src", "alt", "title", "width", "height", "style", "class"],
}
ALLOWED_CSS = ["color", "background-color", "font-weight", "font-size", "text-align", "margin", "padding"]

_md = MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])
_sanitizer = CSSSanitizer(allowed_css_properties=ALLOWED_CSS)

# Vditor 所见即所得粘贴纯文本时输出单 \n 分段；commonmark 不把单换行当段落分隔，
# 会把整篇合并成一个 <p>，导语金边 / 章节大标题等官网样式全部丢失。
# 只对「相邻两个普通文本行」补空行；列表、标题、引用、表格、代码块等结构行不动。
_MD_STRUCT_LINE = re.compile(r"^\s{0,3}(?:#{1,6}\s|[-*+]\s|\d+[.)]\s|>|`{3,}|~{3,}|\||!\[|<)")


def normalize_soft_breaks(body_md: str, *, site: bool = False) -> str:
    lines = (body_md or "").split("\n")
    out: list[str] = []
    in_fence = False
    for i, line in enumerate(lines):
        if site and not in_fence:
            line = protect_numbered_heading(line)
        out.append(line)
        stripped = line.strip()
        if stripped.startswith(("```", "~~~")):
            in_fence = not in_fence
        if i + 1 >= len(lines) or in_fence:
            continue
        nxt = protect_numbered_heading(lines[i + 1]) if site else lines[i + 1]
        # 官网粘贴的标题、问答紧跟列表时，避免被 Markdown 当作最后一项的续行。
        if site and re.match(r"^(?:[-*+]|\d+[.)])\s", line) and starts_section(nxt):
            out.append("")
        elif (
            stripped
            and nxt.strip()
            and not (site and "|" in line and "|" in nxt)
            and not (site and re.fullmatch(r" {0,3}(?:=+|-+)\s*", nxt))
            and not _MD_STRUCT_LINE.match(line)
            and not _MD_STRUCT_LINE.match(nxt)
        ):
            out.append("")
    return "\n".join(out)


def render_body(body_md: str, *, site: bool = False) -> str:
    """Markdown + 内嵌 HTML → 白名单过滤后的 HTML。"""
    raw = _md.render(normalize_soft_breaks(body_md, site=site))
    return bleach.clean(
        raw,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRS,
        protocols=["http", "https", "mailto", "tel"],
        css_sanitizer=_sanitizer,
        strip=True,
    )


def make_slug(publish_date: datetime | None = None) -> str:
    """仅在新建时生成，后续改标题、发布日期都保留原链接。"""
    return f"{publish_date or datetime.now():%Y%m%d}-{secrets.token_hex(4)}"


def make_summary(body_html: str, limit: int = 120) -> str:
    soup = BeautifulSoup(body_html, "html.parser")
    for node in soup.select(".statement-links, .article-slogan, .chapter-number"):
        node.decompose()
    text = soup.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:limit]


# ---------------------------------------------------------------------------
# 官网资讯正文固定模板
#
# 目标：运营在后台粘贴内容（Markdown 或 AI 排版 HTML），无需手动调整，
# 渲染结果即与官网 news/ 目录已上线资讯同一套结构与样式钩子：
#   首行日期            → p.article-slogan
#   首个正文段          → p.article-lead（导语金边）
#   # / ##              → h1.article-heading / h2.statement-h2
#   ###                 → h3.article-subhead（金色左边框小标题）
#   连续图片            → news-photo-grid 图集 / 单张 news-photo
#   末尾固定            → statement-links 返回资讯列表按钮
# ---------------------------------------------------------------------------

_DATE_LINE = re.compile(
    r"^\s*[^<>]{0,40}?\s*(?:\d{4}年\d{1,2}月\d{1,2}日|\d{4}-\d{1,2}-\d{1,2})\s*$"
)
_BACK_BUTTON = (
    '<div class="statement-links">'
    '<a class="btn btn-ghost" href="index.html" style="color:var(--ink)">返回资讯列表 '
    '<span class="arw">→</span></a></div>'
)


def render_site_body(body_md: str, title: str = "") -> str:
    """保留 Markdown 结构，按官网规范处理段落、标题、图集和表格。"""
    soup = BeautifulSoup(render_body(body_md, site=True), "html.parser")
    # 兼容早期 Vditor 上传器误存成普通附件链接的截图。
    for link in soup.select('a[href^="/files/covers/"]'):
        if re.fullmatch(r"[^/]+\.(?:jpe?g|png|webp|gif)", link.get_text(strip=True), re.I):
            link.replace_with(soup.new_tag("img", src=link["href"], alt=""))
    for button in soup.select('.statement-links a[href="index.html"]'):
        button.decompose()
    for links in soup.select(".statement-links"):
        if not links.get_text(strip=True):
            links.decompose()

    # 编辑器可能把多张图和正文放进同一段，按原顺序拆成图片与文字块。
    for paragraph in list(soup.find_all("p", recursive=False)):
        if not paragraph.find("img", recursive=False):
            continue
        part = soup.new_tag("p")
        for child in list(paragraph.contents):
            if child.name == "img":
                if part.get_text(strip=True) or part.find("img"):
                    paragraph.insert_before(part)
                paragraph.insert_before(child.extract())
                part = soup.new_tag("p")
            else:
                part.append(child.extract())
        if part.get_text(strip=True) or part.find("img"):
            paragraph.insert_before(part)
        paragraph.decompose()

    format_article(soup, title)
    out: list[str] = []
    images: list[str] = []
    lead_done = slogan_done = False

    def flush_images():
        if not images:
            return
        figures = "".join(images)
        if len(images) > 1:
            figures = f'<div class="news-photo-grid"><div class="news-photo-grid-inner">{figures}</div></div>'
        out.append(figures)
        images.clear()

    for block in list(soup.contents):
        if not isinstance(block, Tag):
            if not block.strip():
                continue
            paragraph = soup.new_tag("p")
            paragraph.string = str(block)
            block = paragraph
        if block.name == "img":
            if not block.get("src"):
                raise ValueError("正文中有无法读取的图片，请重新上传")
            # 保留 Markdown 渲染器的普通 HTML 标签格式。
            img = str(block).removesuffix("/>") + ">"
            if "alt" in block.attrs and len(block.attrs) == 2:
                img = f'<img src="{html_mod.escape(block["src"])}" alt="{html_mod.escape(block["alt"])}">'
            images.append(f'<figure class="news-photo">{img}</figure>')
            continue
        text = block.get_text(strip=True)
        if block.name == "p" and not text and not block.find("img"):
            continue
        flush_images()
        if (block.name == "p" and re.fullmatch(r"\d{2}", text)
                and getattr(block.find_next_sibling(), "name", None) == "h2"):
            block.name = "div"
            block["class"] = "chapter-number"
        elif block.name in ("h1", "h2", "h3", "h4", "h5", "h6"):
            heading_class = {"h1": "article-heading", "h2": "statement-h2", "h3": "article-subhead"}
            if block.name in heading_class:
                block["class"] = heading_class[block.name]
            lead_done = True
        elif "article-faq" in block.get("class", []):
            lead_done = True
        elif block.name == "p" and not lead_done and text:
            if not slogan_done and ("article-slogan" in block.get("class", []) or _DATE_LINE.match(text)):
                block["class"] = "article-slogan"
                slogan_done = True
            else:
                block["class"] = "article-lead"
                lead_done = True
        elif block.name == "table":
            block["class"] = "info-table"
            block = block.wrap(soup.new_tag("div", attrs={"class": "info-table-wrap"}))
        out.append(str(block))
    flush_images()
    if not out:
        return ""
    out.append(_BACK_BUTTON)
    return "\n".join(out)


# ---------------------------------------------------------------------------
# 正文图片落地：编辑器上传的图片 URL 是后台 /files/...，预览能显示但发布到
# 官网会裂图。打包时把引用的图片从对象存储复制进静态包 news/images/，并改写
# src。与官网既有惯例一致（news/images/01/…、news/images/thumbs/…）。
# ---------------------------------------------------------------------------

_IMG_SRC = re.compile(r'(<img\b[^>]*?\bsrc=")([^"]+)(")', re.I)


def materialize_body_images(body_html: str, out_images: Path, storage, src_prefix: str = "images/", *, tenant_id: int | None = None) -> str:
    """把正文里 /files/<key> 的图片写入静态包 news/images/，src 改为 <src_prefix><name>。

    - 只处理本站 /files/ 图片；http(s)、data:、外链原样保留；
    - 文件名用 key 的哈希前缀，避免同名覆盖；
    - 部署时传入租户 ID，拒绝缺图及跨租户对象；
    - 详情页在 news/ 下、图片在 news/images/ 下，src_prefix 默认 'images/'
      （官网正文图惯例 src="images/12/12_01.jpg"）。
    """
    if not body_html:
        return body_html

    written: dict[str, str] = {}

    def repl(m) -> str:
        src = m.group(2)
        parsed = urlparse(src)
        if tenant_id is not None and parsed.scheme in ("http", "https"):
            prefix = storage.url(f"covers/{tenant_id}/")
            if src.startswith(prefix):
                src = f"/files/covers/{tenant_id}/" + src[len(prefix):]
                parsed = urlparse(src)
        if parsed.scheme or src.startswith(("//", "data:")):
            return m.group(0)
        path = parsed.path
        if not path.startswith("/files/"):
            return m.group(0)
        key = path[len("/files/"):]
        if tenant_id is not None and (not key.startswith(f"covers/{tenant_id}/") or ".." in Path(key).parts):
            raise ValueError("正文图片不属于当前平台")
        if not key or ".." in Path(key).parts:
            return m.group(0)
        if key in written:
            name = written[key]
        else:
            suffix = Path(key).suffix.lower() or ".png"
            if suffix not in {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".bmp"}:
                suffix = ".png"
            name = f"inline-{hashlib.md5(key.encode()).hexdigest()[:12]}{suffix}"
            try:
                data = storage.read(key)
            except Exception as exc:
                if tenant_id is not None:
                    raise ValueError("正文图片读取失败，请重新上传") from exc
                return m.group(0)
            out_images.mkdir(parents=True, exist_ok=True)
            (out_images / name).write_bytes(data)
            written[key] = name
        return f'{m.group(1)}{src_prefix}{name}{m.group(3)}'

    return _IMG_SRC.sub(repl, body_html)
