"""官网资讯的结构识别。仅在净化后的正文顶层处理，不改编辑器原稿。"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

_FAQ = re.compile(
    r"(?:常见问题(?:解答|汇总)?|常见问答|问答|FAQ|Q\s*&\s*A)"
    r"(?:\s*[（(]\s*(?:FAQ|Q\s*&\s*A|常见问题|常见问答)\s*[）)])?[：:]?", re.I,
)
_Q = re.compile(r"^\s*(?:[QＱ]|问(?:题)?)\s*(\d*)\s*[:：]\s*", re.I)
_A = re.compile(r"^\s*(?:[AＡ]|答(?:案|复)?)\s*(\d*)\s*[:：]\s*", re.I)
_CN = "零一二三四五六七八九"
_DIGITS = str.maketrans("０１２３４５６７８９", "0123456789")
_NUMBER = r"(?:0[1-9]|[1-9][0-9])"
_CHAPTER = re.compile(
    rf"^\s*(?:([一二三四五六七八九十]{{1,3}})[、.．]|"
    rf"({_NUMBER})(?:\s*[、.．:：|｜·—–-]+(?![\d.．])|\s+|(?=[\u3400-\u9fff「《“]|$))|"
    rf"[（(【\[]({_NUMBER})[）)】\]])\s*"
)
# 价格、计量、日期、时刻和门牌号即使出现在短行开头也按正文处理。
_UNIT = re.compile(
    r"^(?:年(?!度)|月(?!度)|日(?!常)|元(?!素)|点(?!亮)|时(?!代|光|间)|分(?!享|工|析)|"
    r"天(?!津|水)|人(?!物|才|文|生)|家(?!乡|庭)|[秒折斤克份个万千百号岁次名件位瓶袋层桌楼路%％]|公斤|公里|小时|美元|人民币)"
)
_ITEM = re.compile(r"^\s*(?:([1-9]\d?)(?:[、)]|[.．](?!\d))|[（(]([1-9]\d?)[）)])\s*(?=\S)")
_TEXT = ("p", "h1", "h2", "h3", "h4")
_INLINE_ANSWER = re.compile(r"(?<=[？?\s])(?=(?:[AＡ]|答(?:案|复)?)\s*\d*\s*[:：])", re.I)


def starts_section(text: str) -> bool:
    return bool(_FAQ.fullmatch(text.strip()) or _Q.match(text) or _CHAPTER.match(text.translate(_DIGITS)))


def protect_numbered_heading(line: str) -> str:
    """避免 Markdown 把 01. 标题吞进有序列表，普通 1. 列表仍由原解析器处理。"""
    match = re.match(r"^(0[1-9])[.)]\s+(.+)$", line)
    if match and _short_title(match[2]):
        return f"{match[1]}、{match[2]}"
    return line


def _trim_prefix(tag: Tag, count: int) -> None:
    """标记可能跨越加粗、链接等多个文本节点，保留其余行内样式。"""
    for node in list(tag.strings):
        if not count:
            break
        length = min(len(node), count)
        node.replace_with(node[length:])
        count -= length
    for child in tag.find_all(["strong", "b", "span", "em", "i"], recursive=True):
        if not child.get_text() and not child.find("img"):
            child.decompose()


def _chapter_number(match: re.Match) -> int:
    if match[2] or match[3]:
        return int(match[2] or match[3])
    value = match[1]
    if re.fullmatch(r"[一二三四五六七八九]?十[一二三四五六七八九]?", value):
        tens, units = value.split("十")
        return _CN.index(tens or "一") * 10 + _CN.index(units or "零")
    return _CN.index(value) if len(value) == 1 else 0


def _short_title(text: str) -> bool:
    # 短标题可有一个逗号，如“渠道共建，战略签约”。
    commas = text.count(",") + text.count("，")
    if commas > 1 or len(text) > (24 if commas else 36):
        return False
    return not re.search(r"[。；！;!]", text) and bool(re.search(r"[a-zA-Z\u3400-\u9fff]", text))


def _chapters(soup: BeautifulSoup) -> None:
    previous = 0
    for block in soup.find_all(["p", "h1", "h2", "h3"], recursive=False):
        if block.parent is not soup or block.find(["code", "img", "br"]):
            continue
        text = block.get_text().translate(_DIGITS)
        match = _CHAPTER.match(text)
        if not match:
            continue
        number = _chapter_number(match)
        title = text[match.end():].strip()
        heading = block
        if not number:
            continue
        if not title:
            # 独立编号只能与紧邻的文字标题配对，不跨图、列表或问答。
            heading = block.find_next_sibling()
            if not heading or heading.name not in ("p", "h1", "h2", "h3") or heading.find(["code", "img", "br"]):
                continue
            title = heading.get_text().strip()
            if not title or re.fullmatch(r"\d{1,4}[-./年月日]\d+.*", title) or starts_section(title) or _ITEM.match(title) or _A.match(title):
                continue
        elif match[2] and match[0].strip() == match[2]:
            if _UNIT.match(title):
                continue
            # 10 以上无分隔符的数字更可能是数量，只延续已有章节。
            if number >= 10 and not match[0][-1].isspace() and previous + 1 != number:
                continue
        if heading.name == "p" and not _short_title(title):
            continue
        marker = soup.new_tag("div", attrs={"class": "chapter-number"})
        marker.string = f"{number:02d}"
        block.insert_before(marker)
        if heading is block:
            _trim_prefix(heading, match.end())
        else:
            block.decompose()
        if heading.name == "p":
            heading.name = "h2"
        previous = number


def _ordered_lists(soup: BeautifulSoup) -> None:
    # 只合并连续递增的段落，避免误判价格、日期或孤立的编号。
    def flush():
        if len(run) < 2:
            return
        listing = soup.new_tag("ol")
        if run[0][0] != 1:
            listing["start"] = str(run[0][0])
        run[0][1].insert_before(listing)
        for _, item, length in run:
            _trim_prefix(item, length)
            item.name = "li"
            listing.append(item.extract())

    run = []
    for block in soup.find_all(recursive=False):
        match = _ITEM.match(block.get_text()) if block.name == "p" and not block.find("code") else None
        number = int(match[1] or match[2]) if match else None
        if run and number != run[-1][0] + 1:
            flush()
            run.clear()
        if match:
            run.append((number, block, match.end()))
    flush()


def _pair(question: Tag, in_faq: bool) -> Tag | None:
    # 官网文章回读时 markdownify 会保留二级问答标题和三级问题标题。
    if question.name not in _TEXT or question.find("code"):
        return None
    text = question.get_text()
    q = _Q.match(text)
    titled = in_faq and question.name == "h3"
    if not (q or titled) or not text[q.end() if q else 0:].strip():
        return None
    answer = question.find_next_sibling()
    if not answer or answer.name not in ("p", "ol", "ul"):
        return None
    reply = answer.get_text()
    a = _A.match(reply) if answer.name == "p" else None
    if not a and (not titled or _Q.match(reply)):
        return None
    if q and a and q[1] and a[1] and q[1] != a[1]:
        return None
    if not reply[a.end() if a else 0:].strip():
        # “答：” 后单独起一行列举要点。
        listing = answer.find_next_sibling()
        if not a or not listing or listing.name not in ("ol", "ul") or answer.find("img"):
            return None
        answer.decompose()
        answer, a = listing, None
    if q:
        _trim_prefix(question, q.end())
    if a:
        _trim_prefix(answer, a.end())
    return answer


def _unpack_qa_lists(soup: BeautifulSoup) -> None:
    """只展开整组匹配的 Q/A 项，普通列表、嵌套列表和编号不一致的问答保留原样。"""
    for listing in soup.find_all(["ul", "ol"], recursive=False):
        if listing.find(["ul", "ol", "code", "img", "br"]):
            continue
        items = listing.find_all("li", recursive=False)
        if not items or len(items) % 2 or any(len(li.find_all("p")) > 1 for li in items):
            continue
        for question, answer in zip(items[::2], items[1::2]):
            qt, at = question.get_text(strip=True), answer.get_text(strip=True)
            q, a = _Q.match(qt), _A.match(at)
            if not q or not a or not qt[q.end():] or not at[a.end():] or (q[1] and a[1] and q[1] != a[1]):
                break
        else:
            for li in items:
                if li.p:
                    li.p.unwrap()
                li.name = "p"
                listing.insert_before(li.extract())
            listing.decompose()


def _faq_sections(soup: BeautifulSoup) -> None:
    section = heading = None
    for question in soup.find_all(recursive=False):
        if question.parent is not soup:
            continue
        if question.name in _TEXT and _FAQ.fullmatch(question.get_text().strip()):
            heading, section = question, None
            continue
        answer = _pair(question, heading is not None or section is not None)
        if answer is None:
            section = heading = None
            continue
        if section is None:
            section = soup.new_tag("div", attrs={"class": "article-faq"})
            question.insert_before(section)
            if heading is None:
                heading = soup.new_tag("h2")
                heading.string = "常见问题"
            heading.name = "h2"
            heading["class"] = "statement-h2"
            section.append(heading.extract())
            heading = None
        card = soup.new_tag("div", attrs={"class": "statement-faq"})
        section.append(card)
        question.name = "h3"
        card.append(question.extract())
        card.append(answer.extract())
        following = section.find_next_sibling()
        if answer.name == "p" and following and following.name in ("ol", "ul"):
            card.append(following.extract())


def _split_lines(soup: BeautifulSoup) -> None:
    # 仅拆分具有结构标记的换行段落，普通富文本中的换行保持不变。
    for para in soup.find_all("p", recursive=False):
        if para.find("br", recursive=False):
            lines = [[]]
            for node in list(para.contents):
                if node.name == "br":
                    lines.append([])
                else:
                    lines[-1].append(node)
            texts = ["".join(node.get_text() for node in line) for line in lines]
            if any(starts_section(t) or _ITEM.match(t) for t in texts):
                for line, text in zip(lines, texts):
                    if not text.strip() and not any(node.name and node.find("img") for node in line):
                        continue
                    block = soup.new_tag("p")
                    for node in line:
                        block.append(node.extract())
                    para.insert_before(block)
                para.decompose()
    for para in soup.find_all("p", recursive=False):
        if not para.get_text(strip=True) and not para.find("img"):
            para.decompose()
        elif para.string and not para.find(True) and _Q.match(para.string):
            parts = _INLINE_ANSWER.split(para.string, maxsplit=1)
            if len(parts) == 2 and _A.match(parts[1]):
                para.string = parts[0].rstrip()
                answer = soup.new_tag("p")
                answer.string = parts[1]
                para.insert_after(answer)


def format_article(soup: BeautifulSoup, title: str) -> None:
    _split_lines(soup)
    blocks = soup.find_all(recursive=False)
    if len(blocks) > 1 and title and blocks[0].name in ("p", "h1", "h2") and (
        blocks[0].get_text().strip() == title.strip() and not blocks[0].find(["img", "a"])
    ):
        blocks[0].decompose()
    _ordered_lists(soup)
    _chapters(soup)
    _unpack_qa_lists(soup)
    _faq_sections(soup)


def faq_entities(body_html: str) -> list[dict]:
    """从最终可见问答提取 FAQPage，排除沿用相同卡片样式的「信息来源」。"""
    if "article-faq" not in body_html:
        return []
    entities = []
    for section in BeautifulSoup(body_html, "html.parser").select(".article-faq"):
        heading = section.find("h2")
        if not heading or not _FAQ.fullmatch(heading.get_text(strip=True)):
            continue
        for card in section.select(".statement-faq"):
            question = card.find("h3")
            if not question:
                continue
            name = question.extract().get_text(strip=True)
            answer = card.get_text(" ", strip=True)
            if name and answer:
                entities.append({"@type": "Question", "name": name,
                                 "acceptedAnswer": {"@type": "Answer", "text": answer}})
    return entities
