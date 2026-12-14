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
