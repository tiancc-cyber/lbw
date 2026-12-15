"""新建资讯、官网详情和回读编辑使用相同的章节、问答及列表结构。"""
import json

from bs4 import BeautifulSoup

from app.services.article_format import faq_entities
from app.services.content import render_body, render_site_body
from app.services.news_source import html_to_markdown
from app.services.renderer import render_detail_html


def test_paste_and_reopen_article():
    title = "天津美食攻略｜认准这三样"
    md = f"""{title}

结论先给：在天津想吃一碗甘肃味，认三样就够。

一、辣子：闻香不闻辣
甘肃人吃牛肉面，辣子先闻香。
二、汤：清亮见底
汤要清，不能浑。

1、先喝汤
2、再拌面
常见问题

Q：甘肃小吃是甜的还是辣的？
A：酿皮酸辣，甜醅子是甜的。

问：不吃辣能做吗？
答：可以，点单时说明。"""
    body = render_site_body(md, title)
    for html in (body, render_site_body(html_to_markdown(body), title)):
        doc = BeautifulSoup(html, "html.parser")
        assert title not in doc.get_text()
        assert doc.select_one(".article-lead").text.startswith("结论先给")
        assert [n.text for n in doc.select(".chapter-number")] == ["01", "02"]
        assert [h.text for h in doc.select(".chapter-number + h2.statement-h2")] == ["辣子：闻香不闻辣", "汤：清亮见底"]
        assert [li.text for li in doc.select("ol > li")] == ["先喝汤", "再拌面"]
        assert len(doc.select(".article-faq > h2.statement-h2")) == 1
        assert [q.text for q in doc.select(".statement-faq > h3")] == ["甘肃小吃是甜的还是辣的？", "不吃辣能做吗？"]
        assert [a.text for a in doc.select(".statement-faq > p")] == ["酿皮酸辣，甜醅子是甜的。", "可以，点单时说明。"]
        assert len(doc.select(".statement-links")) == 1
    assert "article-faq" not in render_body(md)


def test_rich_paste_preserves_links_and_escaped_text():
    md = ('<p>十一、<b>到店方式</b><br>乘地铁到店。<br>Q&amp;A<br>'
          '<b>Q1：</b>地址在哪里？<br><strong>A1：</strong><a href="/stores">查看门店</a>'
          '<br>Q2: 需要预约吗？<br>A2: 不用。</p>')
    html = render_site_body(md)
    assert '<div class="chapter-number">11</div>' in html
    assert '<h2 class="statement-h2"><b>到店方式</b></h2>' in html
    assert '<a href="/stores">查看门店</a>' in html
    assert len(faq_entities(html)) == 2
    assert faq_entities(html)[0]["acceptedAnswer"]["text"] == "查看门店"


def test_lists_and_faq_without_empty_lines():
    html = render_site_body("1. 一份牛肉面\n2. 一盘小菜\n常见问题\nQ: 辣吗？ A: 可单放。\n（3）酿皮\n（4）甜醅子")
    doc = BeautifulSoup(html, "html.parser")
    assert [li.text for li in doc.select("ol li")] == ["一份牛肉面", "一盘小菜", "酿皮", "甜醅子"]
    assert doc.select_one(".statement-faq ol")["start"] == "3"
    assert doc.select_one(".statement-faq p").text == "可单放。"
    assert doc.get_text().count("常见问题") == 1


def test_unmatched_markers_and_literals_are_unchanged():
    html = render_site_body("一、这是有标点的完整句子，保留原样。\n12.50 元\nQ1：问题？\nA2：其他答案\n\n"
                            "~~~\nQ: 代码\nA: 代码\n~~~\n\n> Q：引用\n> A：引用\n\n## 信息来源\n### 原始报道\n内容")
    assert "chapter-number" not in html and "statement-faq" not in html
    assert "Q1：问题？" in html and "A2：其他答案" in html and "12.50 元" in html
    assert "Q: 代码" in html and "Q：引用" in html
    assert not faq_entities(html)


def test_visible_faq_schema_excludes_source_cards():
    article = dict(slug="qa", title="攻略", category="品牌动态", publish_date=None)
    source = '<div class="article-faq"><h2>信息来源</h2><div class="statement-faq"><h3>原文</h3><p>来源</p></div></div>'
    assert not faq_entities(source)
    html = render_detail_html({**article, "body_html": render_site_body("**Q：** 辣吗？\n**A：** 看口味。") + source}, {})
    graph = json.loads(BeautifulSoup(html, "html.parser").select_one('script[type="application/ld+json"]').string)["@graph"]
    faq, = [item for item in graph if item["@type"] == "FAQPage"]
    assert faq["mainEntity"] == [{"@type": "Question", "name": "辣吗？",
                                  "acceptedAnswer": {"@type": "Answer", "text": "看口味。"}}]


def test_answer_can_be_a_numbered_list():
    doc = BeautifulSoup(render_site_body("20 元一份\n12 月开业\nQ1：能加什么？\nA1：\n1、辣子\n2、香菜"), "html.parser")
    assert not doc.select(".chapter-number")
    assert [li.text for li in doc.select(".statement-faq ol > li")] == ["辣子", "香菜"]
    assert len(faq_entities(render_site_body(html_to_markdown(str(doc))))) == 1


def test_compact_chapters_with_commas_and_reopening():
    body = render_site_body("12月12日下午，大会召开。\n01换届盛会\n正文。\n02渠道共建，战略签约\n正文。\n03面向未来\n甘肃特色产品走向全国")
    for html in (body, render_site_body(html_to_markdown(body))):
        doc = BeautifulSoup(html, "html.parser")
        assert [n.text for n in doc.select(".chapter-number")] == ["01", "02", "03"]
        assert [h.text for h in doc.select(".chapter-number + h2.statement-h2")] == [
            "换届盛会", "渠道共建，战略签约", "面向未来"]
        assert doc.select_one(".article-lead").text.startswith("12月12日")
        assert doc.find("p", string="甘肃特色产品走向全国")


def test_chapter_variants():
    for prefix in ("01", "01 ", "０１｜", "01：", "01 — ", "01. ", "01、", "（01）", "【01】", "01\n", "01\n\n", "一、", "## 01 "):
        doc = BeautifulSoup(render_site_body(prefix + "换届盛会\n这是一段正文。"), "html.parser")
        assert [n.text for n in doc.select(".chapter-number")] == ["01"], prefix
        assert doc.select_one(".chapter-number + h2.statement-h2").text == "换届盛会"
        assert doc.find("p", string="这是一段正文。")
    doc = BeautifulSoup(render_site_body("<p><b>01</b><br><strong>天津商会</strong><br>正文。<br>02渠道共建，战略签约</p>"), "html.parser")
    assert [h.text for h in doc.select("h2")] == ["天津商会", "渠道共建，战略签约"]
    assert doc.select_one("h2 strong")


def test_skip_dates_prices_lists_and_isolated_numbers():
    md = ("01月12日开业\n12月12日\n01:30 开始\n12.50 元\n01 元起\n20家门店\n01号店\n"
          "2026年12月15日\n01这是正文，带有标点。\n01\n\n![图](images/test.jpg)\n\n"
          "1. 一份面\n2. 一杯茶\n\n> 01引文\n\n```\n01. 代码\n```")
    doc = BeautifulSoup(render_site_body(md), "html.parser")
    assert not doc.select(".chapter-number")
    assert len(doc.select("ol li")) == 2
    assert doc.select_one("pre").text.strip() == "01. 代码"


def test_markdown_guide_preview_and_reopen():
    md = """# 活动回顾

**导语**，欢迎光临。

## 01 现场交流

### 活动亮点

> 引用文字

- [查看门店](/stores)
- ~~原价~~ *优惠价*

品种 | 价格
--- | ---
牛肉面 | 18 元

![门店](images/photo.jpg)

## 常见问题（Q&A）

- **Q1：** 需要预约吗？
- **A1：** **不需要**。
- **Q2：** 地址在哪里？
- **A2：** [查看地图](/map)
"""
    html = render_site_body(md, "活动回顾")
    for body in [html, render_site_body(html_to_markdown(html), "活动回顾")]:
        doc = BeautifulSoup(body, "html.parser")
        assert doc.select_one(".chapter-number + h2").text == "现场交流"
        assert doc.select_one("h3.article-subhead").text == "活动亮点"
        assert doc.select_one("blockquote") and doc.select_one("ul li s")
        assert doc.select_one("table.info-table td").text == "牛肉面"
        assert doc.select_one("figure img")["src"] == "images/photo.jpg"
        assert len(doc.select("h2")) == 2
        assert len(doc.select(".statement-faq")) == 2
        assert doc.select_one(".statement-faq a")["href"] == "/map"
        assert len(faq_entities(body)) == 2


def test_markdown_qa_forms():
    for md in [
        "## Q&A\n\n**Q：** 营业吗？\n**A：** 营业。",
        "## FAQ\n\n### 营业吗？\n\n营业。",
        "## 常见问题\n\n问：营业吗？\n答：营业。",
        "Q1: 营业吗？ A1: 营业。",
    ]:
        body = render_site_body(md)
        item, = faq_entities(body)
        assert item["name"] == "营业吗？" and item["acceptedAnswer"]["text"] == "营业。"
    assert "<ul>" in render_site_body("- Q1：地址？\n- A2：天津。")


def test_short_article_filename():
    from datetime import datetime
    import re
    from app.services.content import make_slug

    date = datetime(2026, 12, 15)
    first = make_slug(date)
    assert re.fullmatch("20261215-[a-f0-9]{8}", first)
    assert first != make_slug(date)


def test_markdown_levels_lists_and_code_survive_edit():
    md = """# 资讯标题

导语正文。

# 第一部分
## 合作项目
### 现场交流
#### 到场嘉宾
##### 签约仪式
###### 备注

1. 准备
   - 资料
   - 场地
2. 执行

> 保留引用

---

```text
## 这是代码
```
"""
    html = render_site_body(md, '资讯标题')
    for body in (html, render_site_body(html_to_markdown(html), '资讯标题')):
        doc = BeautifulSoup(body, 'html.parser')
        assert '资讯标题' not in doc.get_text()
        assert [h.name for h in doc.select('h1,h2,h3,h4,h5,h6')] == ['h1','h2','h3','h4','h5','h6']
        assert len(doc.select("ol > li > ul > li")) == 2
        assert doc.select_one("blockquote") and doc.select_one("hr")
        assert doc.select_one("pre code").text.strip() == '## 这是代码'
