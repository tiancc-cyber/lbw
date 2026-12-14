"""从分发目标构建独立的文章/视频命令。旧版占位账号没有 mode，不能直接投递。"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from ..storage import get_storage
from . import social_upload as sau
from .content import render_body

MAX_VIDEO_BYTES = 100 * 1024 * 1024
VIDEOS = {"weibo", "tencent", "baijiahao", "alipay", "hupu"}
ARTICLES = {"zhihu", "dayu", "xueqiu", "toutiao"}
DECLARATIONS = {
    "xueqiu": {"不添加创作声明", "本文包含AI生成内容"},
    "dayu": {"无需标注", "AI生成", "虚构演绎", "营销信息", "转载", "个人观点", "不适宜未成年人"},
}


def channels_schedule(target: dict) -> str | None:
    if target.get("platform") != "tencent" or not target.get("publish_at"):
        return None
    try:
        schedule = sau.normalize_publish_at(target["publish_at"], channels=True)
    except sau.SocialUploadError as exc:
        raise ValueError(str(exc)) from exc
    if not schedule:
        raise ValueError("请重新选择视频号定时时间")
    return schedule


def validate_media(target: dict, tenant_id: int, title: str, keys: list[str] | None = None):
    platform = target["platform"]
    if platform not in VIDEOS | ARTICLES:
        raise ValueError("该平台尚未接入分发，请重新选择平台")
    label = sau.platform_meta(platform)["label"]
    channels_schedule(target)
    if platform == "tencent" and target.get("mode") == "image":
        if target.get("video_key"):
            raise ValueError("视频号图文不接受视频文件")
        if len(title) > 22:
            raise ValueError("视频号图文标题最多 22 字")
        if not keys or len(keys) > 18:
            raise ValueError("视频号图文请选择 1 至 18 张配图")
        for key in keys:
            if not re.fullmatch(rf"(?:douyin-images|wechat-covers)/{tenant_id}/[a-f0-9]{{32}}[.](?:png|jpe?g|webp|bmp)", key):
                raise ValueError("视频号配图格式或所属公司不正确")
        return
    if target.get("mode") != sau.platform_meta(platform)["kind"]:
        raise ValueError(f"{label}为旧版占位目标，请重新选择并保存发布设置")
    if platform != "tencent" and target.get("publish_at"):
        raise ValueError(f"{label}目前仅支持立即提交")
    if platform in VIDEOS:
        if not re.fullmatch(rf"social-videos/{tenant_id}/[a-f0-9]{{32}}[.]mp4", target.get("video_key") or ""):
            raise ValueError(f"请为{label}上传当前租户的 MP4 视频")
        return
    if platform == "toutiao" and target.get("video_key"):
        raise ValueError("今日头条当前只支持图文文章，请移除视频文件")
    if platform == "dayu" and not 5 <= len(title) <= 50:
        raise ValueError("大鱼号标题需 5～50 字")
    if platform == "zhihu" and len(title) > 100:
        raise ValueError("知乎标题最多 100 字")
    if platform in DECLARATIONS and target.get("declaration") not in DECLARATIONS[platform]:
        raise ValueError(f"请选择{label}的创作声明或信息来源")
    if platform == "dayu" and target.get("declaration") == "转载":
        url = urlsplit(target.get("source_url") or "")
        if url.scheme not in ("https", "http") or not url.hostname:
            raise ValueError("大鱼号转载需填写原文链接")


def _append_toutiao_topics(soup: BeautifulSoup, tags: list[str]) -> None:
    text = soup.get_text()
    topics = []
    for tag in tags:
        name = tag.strip().strip("#＃").strip()
        if not name or name in topics:
            continue
        if not re.search(r"[#＃]" + re.escape(name) + r"(?=[#＃\s，。！？、,.!?]|$)", text):
            topics.append(name)
    if topics:
        paragraph = soup.new_tag("p")
        paragraph.string = " ".join(f"#{name}#" for name in topics)
        soup.append(paragraph)


def _article_file(root: Path, body: str, keys: list[str], tenant_id: int, *,
                  toutiao_tags: list[str] | None = None) -> Path:
    # 只给外部工具传递本次拷贝的文件，防止从用户输入的 HTML 读取任意本地路径。
    soup = BeautifulSoup(render_body(body), "html.parser")
    storage = get_storage()
    used = set()
    for img in soup.find_all("img"):
        src = img.get("src", "")
        key = next((k for k in keys if src == storage.url(k)), None)
        if not key and src.startswith("/files/"):
            key = src[7:]
        if not key or not re.fullmatch(rf"(?:douyin-images|wechat-covers)/{tenant_id}/[a-f0-9]{{32}}[.](?:png|jpe?g|webp|bmp)", key):
            raise ValueError("正文含外链或无法读取的图片，请用编辑器上传后重新插入")
        used.add(key)
        img["src"] = Path(key).name
    for key in keys:
        if not re.fullmatch(rf"(?:douyin-images|wechat-covers)/{tenant_id}/[a-f0-9]{{32}}[.](?:png|jpe?g|webp|bmp)", key):
            raise ValueError("配图格式或所属公司不正确")
        if key not in used:
            soup.append(soup.new_tag("img", src=Path(key).name))
    for key in used.union(keys):
        data = storage.read(key)
        if not data or len(data) > sau.MAX_IMAGE_BYTES:
            raise ValueError("文章配图为空或超过 10 MB")
        (root / Path(key).name).write_bytes(data)
    if toutiao_tags:
        _append_toutiao_topics(soup, toutiao_tags)
    path = root / "article.html"
    path.write_text(str(soup), encoding="utf-8")
    return path


@sau.exclusive_account
def publish_media(account, target: dict, title: str, body: str, note: str, keys: list[str], tags: list[str]):
    platform = account.platform
    validate_media(target, account.tenant_id, title, keys)
    if platform == "tencent" and target.get("mode") == "image":
        description = note + ("\n" + " ".join("#" + tag for tag in tags) if tags else "")
        length = len(description.encode("utf-16-le")) // 2
        if length > 1000:
            raise ValueError(f"视频号图文描述含话题共 {length} 个字符，最多 1000 个，请精简后提交。")
    with TemporaryDirectory(prefix="ops-media-") as directory:
        root = Path(directory)
        action = "upload-video" if platform in VIDEOS else "upload-article"
        cmd = [sau.sau_command(), platform, action, "--account", account.account_key, "--title", title]
        if platform == "tencent" and target.get("mode") == "image":
            # 云端和本地存储都只通过已校验的 key 读取，按用户选图顺序传递。
            paths = []
            for index, key in enumerate(keys):
                data = get_storage().read(key)
                if not data or len(data) > sau.MAX_IMAGE_BYTES:
                    raise ValueError("视频号配图为空或超过 10 MB")
                path = root / f"{index:02d}{Path(key).suffix}"
                path.write_bytes(data)
                paths.append(str(path))
            cmd = [sau.sau_command(), platform, "upload-note", "--account", account.account_key,
                   "--title=" + title, "--note=" + note, "--tags=" + ",".join(tags), "--images", *paths]
        elif platform in VIDEOS:
            video = root / "video.mp4"
            data = get_storage().read(target["video_key"])
            if len(data) > MAX_VIDEO_BYTES or data[4:8] != b"ftyp":
                raise ValueError("视频格式或大小不符合要求")
            video.write_bytes(data)
            cmd.extend(["--file", str(video), "--desc", note])
            if tags:
                cmd.extend(["--tags", ",".join(tags)])
        else:
            article_file = _article_file(root, body, keys, account.tenant_id,
                                         toutiao_tags=tags if platform == "toutiao" else None)
            cmd.extend(["--content-file", str(article_file)])
            if platform == "dayu":
                cmd.extend(["--source", target["declaration"]])
                if target["declaration"] == "转载":
                    cmd.extend(["--source-url", target["source_url"]])
            if platform == "xueqiu":
                cmd.extend(["--declaration", target["declaration"]])
        if schedule := channels_schedule(target):
            cmd.extend(["--schedule", schedule])
        headless = os.getenv("DOUYIN_PUBLISH_HEADLESS")
        if platform == "toutiao":
            headless = os.getenv("TOUTIAO_PUBLISH_HEADLESS", "1")
        if headless != "1":
            cmd.append("--headed")
        sau.stage_cookie(account, account.account_key, platform)
        try:
            result = sau.run_command(cmd, cwd=sau.tool_root(), timeout=sau.settings.social_upload_timeout)
        except Exception:
            sau.clear_cookie_file(account.account_key, platform)
            raise
        ok = result["returncode"] == 0
        if ok and platform in ARTICLES:
            # 文章命令即使只准备好编辑器也可能正常退出，必须检查结构化回执。
            output = result["stdout"].strip()
            try:
                receipt = json.loads(output[output.rfind("\n{") + 1:])
                ok = receipt.get("success") is True and receipt.get("status") in {"submitted", "published"}
            except (ValueError, AttributeError):
                ok = False
        elif ok:
            ok = sau.submitted(result)
        try:
            cookie = sau.capture_cookie(account.account_key, platform)
        except sau.SocialUploadError:
            cookie = None  # 已有提交回执时，沿用数据库中的原登录态
        return {"success": ok, "cookie_text": cookie,
                "error": None if ok else (sau._error_from(result) if result["returncode"] else "未收到提交确认，请先核对平台发布记录")}
