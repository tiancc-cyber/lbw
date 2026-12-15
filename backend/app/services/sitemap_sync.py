"""官网站点地图同步：只替换 news 区块，其余全站 URL 原样保留。

sitemap.xml 是全站文件（含 about/faq/stores/brochure 等），平台只负责资讯部分。
因此不重新生成整份，而是读官网源目录的 sitemap 作为基线，移除旧的 news 详情页
<url> 条目，再按当前上线资讯重新插入；域名、栏目优先级沿用官网既有格式。
"""
from __future__ import annotations

import html
import re
from datetime import datetime
from pathlib import Path

# news/<slug>.html 的 url 块；news/ 目录页那条不匹配（loc 以 / 结尾），保持原样
_DETAIL_BLOCK = re.compile(
    r"\s*<url>\s*<loc>(?P<loc>[^<]*?/news/[^/<>]+\.html)</loc>.*?</url>", re.S
)


def _domain(brand: dict) -> str:
    return (brand.get("site_url") or brand.get("domain") or "").rstrip("/")


def sync_sitemap(
    source_root: Path | None,
    articles: list[dict],
    brand: dict,
    out_dir: Path,
    *,
    remove_slug: str | None = None,
) -> bool:
    """把上线资讯同步进 sitemap.xml 并写入静态包。

    - 以 source_root/sitemap.xml 为基线；源目录缺失或无 sitemap 时返回 False，
      由调用方决定是否跳过（避免生成只含 news 的残缺 sitemap 覆盖全站）。
    - 保留 news/ 目录页块与所有非 news 详情页块，只重排 news 详情页块。
    - 返回是否成功写入。
    """
    if source_root is None:
        return False
    src = source_root / "sitemap.xml"
    if not src.is_file():
        return False
    text = src.read_text(encoding="utf-8")

    if remove_slug is not None:
        # 下架只移除指定 URL。保留其他资讯原有的更新时间、优先级与收录范围。
        suffix = f"/news/{remove_slug}.html"
        result = _DETAIL_BLOCK.sub(
            lambda match: "" if match["loc"].endswith(suffix) else match[0], text
        )
        (out_dir / "sitemap.xml").write_text(result, encoding="utf-8")
        return True

    site = _domain(brand)
    # 1) 移除旧的 news 详情页块（兼容任意域名，避免 brand 换域名后残留旧条目）
    text = _DETAIL_BLOCK.sub("", text)

    # 2) 生成新的 news 详情页块，插在 </urlset> 前
    blocks: list[str] = []
    for a in articles:
        iso = a["publish_date"].strftime("%Y-%m-%d") if isinstance(a.get("publish_date"), datetime) else str(a.get("publish_date") or "")[:10]
        loc = f"{site}/news/{html.escape(str(a['slug']))}.html"
        blocks.append(
            "  <url>\n"
            f"    <loc>{loc}</loc>\n"
            f"    <lastmod>{iso}</lastmod>\n"
            "    <changefreq>monthly</changefreq>\n"
            "    <priority>0.7</priority>\n"
            "  </url>"
        )
    inserted = ("\n" + "\n".join(blocks) + "\n") if blocks else "\n"
    close = "</urlset>"
    if close in text:
        text = text.replace(close, inserted + close, 1)
    else:
        text = text.rstrip() + inserted + close + "\n"

    dest = out_dir / "sitemap.xml"
    dest.write_text(text, encoding="utf-8")
    return True
