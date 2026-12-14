"""微信公众号草稿箱发布服务。

流程：AppID+AppSecret 换取 access_token（内存缓存，提前过期）→
上传封面永久图片素材（用户上传优先，否则提取正文首图）→ 批量添加草稿。

网络调用集中在令牌、封面、正文图片和草稿接口，
便于测试时替换成 mock，不必真连微信服务器。
"""
from __future__ import annotations

import base64
import re
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

import httpx
import ipaddress
import socket
import ssl
import mimetypes
from bs4 import BeautifulSoup

from ..storage import get_storage

WX_API = "https://api.weixin.qq.com/cgi-bin"
MAX_COVER_BYTES = 10 * 1024 * 1024  # 微信永久图片素材上限 10MB
MAX_BATCH = 8  # draft/add 单次最多 8 篇图文
TOKEN_TTL = 7000  # 微信 token 有效期 7200s，提前 200s 过期


class WechatError(RuntimeError):
    """微信接口或素材准备失败，错误信息可直接展示给用户。"""


@dataclass
class _Token:
    value: str
    expire_at: float


_tokens: dict[tuple[int, int, str], _Token] = {}
_token_lock = threading.Lock()


def clear_token_cache(tenant_id: int, account_id: int | None = None) -> None:
    """账号密钥变更时清掉缓存，避免用旧 token 发布。"""
    with _token_lock:
        for key in list(_tokens):
            if key[0] == tenant_id and (account_id is None or key[1] == account_id):
                _tokens.pop(key, None)


def _check_wx(data: dict, action: str) -> dict:
    code = data.get("errcode", 0)
    if code not in (0, None):
        raise WechatError(f"{action}失败：{data.get('errmsg') or '未知错误'}（errcode={code}）")
    return data


# ---- 可被测试替换的微信 HTTP 调用 ----
class WechatConnectionError(WechatError):
    """本机或网络问题，尚不能判断凭证是否有效。"""


def _token_failure(code: int, message: str) -> str:
    hints = {
        -1: "微信服务繁忙，请稍后重试。",
        40013: "AppID 无效。请从该公众号开发设置复制 AppID，勿填原始 ID 或微信号。",
        40001: "AppSecret 错误或与 AppID 不匹配。请在「编辑」中重新填写同一公众号的最新 AppSecret。",
        40125: "AppSecret 无效。请在「编辑」中填写该公众号最新的 AppSecret。",
        40002: "获取凭证的请求参数有误，请联系管理员检查后端版本。",
        41002: "缺少 AppID，请编辑公众号配置。",
        41004: "缺少 AppSecret，请编辑公众号配置。",
        45009: "微信接口调用次数已达上限，请稍后重试或检查调用额度。",
        48001: "该公众号没有接口权限，请检查开发者设置和接口权限。",
        89501: "出口 IP 正在等待公众号管理员确认，请联系管理员处理。",
        89503: "本次调用需要公众号管理员确认出口 IP，请联系管理员。",
        89506: "管理员已拒绝此 IP 的调用，请联系管理员，24 小时后再试。",
        89507: "管理员已拒绝此 IP 的调用，请联系管理员，1 小时后再试。",
    }
    if code == 40164:
        # 只提取并解析微信返回的 IP，不回显错误原文、请求 URL 或凭证。
        found = re.search(r"\binvalid ip\s+([a-f0-9:.]+)", message, re.I)
        address = ""
        if found:
            try:
                address = " " + str(ipaddress.ip_address(found[1]))
            except ValueError:
                pass
        hint = f"微信识别到的服务器出口 IP{address} 不在白名单中。请在该公众号的「IP 白名单」中添加此出口 IP，保存后重新检查。"
    else:
        hint = hints.get(code, "微信未签发访问凭证，请根据错误码核查公众号开发设置。")
    return f"微信错误 {code} · {hint}"


def wx_get_token(app_id: str, app_secret: str) -> str:
    try:
        response = httpx.get(
            f"{WX_API}/token",
            params={"grant_type": "client_credential", "appid": app_id, "secret": app_secret},
            timeout=15,
        )
    except ImportError as exc:
        if "socks" in str(exc).lower():
            raise WechatConnectionError("后端启用了 SOCKS 代理，但缺少 socksio 依赖。请管理员安装后端依赖并重启服务。") from None
        raise WechatConnectionError("后端网络依赖缺失，请管理员检查安装环境。") from None
    except httpx.TimeoutException:
        raise WechatConnectionError("请求微信接口超时。请检查服务器网络和代理，稍后重试。") from None
    except httpx.ProxyError:
        raise WechatConnectionError("服务器代理连接失败，请管理员检查代理地址和端口。") from None
    except httpx.RequestError as exc:
        cause = exc
        while cause:
            if isinstance(cause, socket.gaierror):
                raise WechatConnectionError("服务器无法解析 api.weixin.qq.com，请管理员检查 DNS。") from None
            if isinstance(cause, ssl.SSLError) or "CERTIFICATE_VERIFY_FAILED" in str(cause):
                raise WechatConnectionError("微信接口安全连接失败，请管理员检查系统时间、证书和代理。") from None
            cause = cause.__cause__
        raise WechatConnectionError("服务器无法连接 api.weixin.qq.com，请管理员检查网络和代理。") from None
    if not response.is_success:
        raise WechatConnectionError(f"微信接口返回 HTTP {response.status_code}，请稍后重试或检查网络代理。")
    try:
        data = response.json()
        if not isinstance(data, dict):
            raise ValueError
        code = int(data.get("errcode", 0))
    except (ValueError, TypeError):
        raise WechatConnectionError("微信接口未返回有效的 JSON 数据，请检查服务器网络和代理。") from None
    if code:
        raise WechatError(_token_failure(code, str(data.get("errmsg", ""))))
    token = data.get("access_token")
    if not isinstance(token, str) or not token:
        raise WechatConnectionError("微信响应中缺少访问凭证，请稍后重试。")
    return token


def wx_upload_image(token: str, filename: str, image: bytes) -> str:
    if not re.search(r"\.(jpg|jpeg|png|gif|bmp)$", filename, re.I):
        filename = f"{filename or 'cover'}.jpg"
    response = httpx.post(
        f"{WX_API}/material/add_material",
        params={"access_token": token, "type": "image"},
        files={"media": (filename, image, "image/jpeg")},
        timeout=60,
    )
    if not response.is_success:
        raise WechatError(f"微信接口异常（HTTP {response.status_code}）")
    data = _check_wx(response.json(), "上传封面素材")
    media_id = data.get("media_id")
    if not media_id:
        raise WechatError("上传封面素材失败：微信未返回 media_id")
    return media_id


def wx_add_draft(token: str, articles: list[dict]) -> str:
    response = httpx.post(
        f"{WX_API}/draft/add",
        params={"access_token": token},
        json={"articles": articles},
        timeout=60,
    )
    if not response.is_success:
        raise WechatError(f"微信接口异常（HTTP {response.status_code}）")
    data = _check_wx(response.json(), "添加草稿")
    if not data.get("media_id"):
        raise WechatError("微信未返回草稿编号，请核对草稿箱后再操作")
    return data["media_id"]


def get_access_token(tenant_id: int, account_id: int, app_id: str, app_secret: str) -> str:
    key = (tenant_id, account_id, app_id)
    with _token_lock:
        cached = _tokens.get(key)
        if cached and cached.expire_at > time.time():
            return cached.value
    token = wx_get_token(app_id, app_secret)
    with _token_lock:
        _tokens[key] = _Token(token, time.time() + TOKEN_TTL)
    return token


# ---- HTML / 图片处理 ----
_IMG_RE = re.compile(r"<img\b[^>]*\bsrc\s*=\s*[\"']([^\"']+)[\"']", re.I)


def extract_first_image(html: str) -> str | None:
    match = _IMG_RE.search(html or "")
    return match.group(1).strip() if match else None


def sanitize_html(html: str) -> str:
    """移除微信草稿不接受或存在风险的标签/事件属性，保留正文样式。"""
    text = html or ""
    text = re.sub(
        r"<(script|iframe|object|embed|link|meta)\b[^>]*>.*?</\1\s*>",
        "", text, flags=re.I | re.S,
    )
    text = re.sub(r"<\s*(script|iframe|object|embed|link|meta)\b[^>]*/?\s*>", "", text, flags=re.I)
    text = re.sub(
        r"\bon[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)",
        "", text, flags=re.I,
    )
    text = re.sub(
        r"(href|src)\s*=\s*([\"'])javascript:[^\"']*\2",
        r'\1="#"', text, flags=re.I,
    )
    return text


def fetch_image(source: str) -> tuple[bytes, str]:
    """把封面来源（本地 /files/、data URI、外部 URL 或存储 key）读成字节。"""
    if source.startswith("data:image/"):
        match = re.match(r"data:image/([a-zA-Z0-9]+);base64,(.*)", source, re.S)
        if not match:
            raise WechatError("正文图片的 base64 格式不正确")
        ext = match.group(1).lower().replace("jpeg", "jpg")
        return base64.b64decode(match.group(2)), f"cover.{ext}"

    if source.startswith("/files/"):
        key = source[len("/files/"):]
        return get_storage().read(key), Path(key).name

    if source.startswith(("http://", "https://")):
        url = urlparse(source)
        storage = get_storage()
        base = storage.url("")
        if source.startswith(base):
            key = source[len(base):]
            return storage.read(key), Path(key).name
        if not url.hostname or url.username or url.password or url.port not in (None, 80, 443):
            raise WechatError("外链图片地址无效，请上传到编辑器")
        addresses = socket.getaddrinfo(url.hostname, url.port or 443, type=socket.SOCK_STREAM)
        if not addresses or not all(ipaddress.ip_address(a[4][0]).is_global for a in addresses):
            raise WechatError("请将内网图片上传到编辑器")
        # 使用已校验的地址，保留 TLS 主机名校验，禁止跳转至其他主机。
        address = addresses[0][4][0]
        pinned = httpx.URL(source).copy_with(host=address)
        with httpx.Client(trust_env=False, timeout=30) as client:
            with client.stream("GET", pinned, headers={"Host": url.netloc},
                               extensions={"sni_hostname": url.hostname}) as response:
                if not response.is_success or not response.headers.get("content-type", "").startswith("image/"):
                    raise WechatError("外链图片无法读取，请上传到编辑器")
                data = bytearray()
                for block in response.iter_bytes():
                    data.extend(block)
                    if len(data) > MAX_COVER_BYTES:
                        raise WechatError("图片超过 10 MB")
        return bytes(data), Path(url.path).name or "cover.jpg"

    # 相对路径按存储 key 处理
    try:
        return get_storage().read(source), Path(source).name
    except Exception as exc:  # noqa: BLE001
        raise WechatError(f"无法读取封面图片：{source[:120]}") from exc


def prepare_cover(article, token: str) -> str:
    """用户上传的封面优先，否则取正文第一张图，上传微信永久素材。"""
    source = None
    if getattr(article, "cover_key", None):
        source = get_storage().url(article.cover_key)
    if not source:
        source = extract_first_image(article.content_html)
    if not source:
        raise WechatError("未上传封面，且正文没有可提取的图片")

    base = get_storage().url("")
    if source.startswith(base):
        key = source[len(base):]
        if not re.fullmatch(rf"(?:wechat-covers|douyin-images)/{article.tenant_id}/[a-f0-9]{{32}}[.][a-zA-Z]+", key):
            raise WechatError("封面不属于当前平台，请重新上传")
    elif not source.startswith(("https://", "http://", "data:image/")):
        raise WechatError("请重新上传封面图片")
    image, filename = fetch_image(source)
    if not image:
        raise WechatError("封面图片内容为空")
    if len(image) > MAX_COVER_BYTES:
        raise WechatError("封面图片超过微信 10MB 限制")
    return wx_upload_image(token, filename, image)


def wx_upload_body_image(token: str, filename: str, image: bytes) -> str:
    response = httpx.post(
        f"{WX_API}/media/uploadimg", params={"access_token": token},
        files={"media": (filename, image, mimetypes.guess_type(filename)[0] or "image/jpeg")},
        timeout=60,
    )
    if not response.is_success:
        raise WechatError(f"上传正文图片失败（HTTP {response.status_code}）")
    data = _check_wx(response.json(), "上传正文图片")
    if not data.get("url"):
        raise WechatError("微信未返回正文图片地址")
    return data["url"]


def _draft_content(article, token: str) -> str:
    soup = BeautifulSoup(sanitize_html(article.content_html), "html.parser")
    uploaded = {}
    for tag in soup.find_all("img"):
        src = (tag.get("src") or "").strip()
        tag.attrs.pop("srcset", None)
        if urlparse(src).hostname == "mmbiz.qpic.cn":
            continue
        if src not in uploaded:
            base = get_storage().url("")
            if src.startswith(base) and not re.fullmatch(
                rf"(?:wechat-covers|douyin-images)/{article.tenant_id}/[a-f0-9]{{32}}[.][a-zA-Z]+", src[len(base):]
            ):
                raise WechatError("正文图片不属于当前平台，请重新上传")
            if not src.startswith(("/files/", "data:image/", "https://", "http://")):
                raise WechatError("请在编辑器中重新上传正文图片")
            data, filename = fetch_image(src)
            if not data or len(data) > MAX_COVER_BYTES:
                raise WechatError("正文图片为空或超过 10 MB")
            uploaded[src] = wx_upload_body_image(token, filename, data)
        tag["src"] = uploaded[src]
    return str(soup)


def _article_payload(article, media_id: str, token: str) -> dict:
    return {
        "title": article.title[:64],
        "author": (article.author or "")[:8],
        "digest": (article.digest or "")[:120],
        "content": _draft_content(article, token),
        "content_source_url": "",
        "thumb_media_id": media_id,
        "need_open_comment": 0,
        "only_fans_can_comment": 0,
    }


def _result(account, article, success: bool, error: str | None = None, draft_id: str = "") -> dict:
    return {
        "account_id": account.id,
        "account_name": account.name,
        "article_id": article.id,
        "article_title": article.title,
        "success": success,
        "error": error,
        "draft_media_id": draft_id,
    }


def publish_to_account(account, articles: list) -> list[dict]:
    """把选中的文章发布到同一个公众号草稿箱，返回逐篇结果。"""
    from ..core.security import decrypt_credential

    try:
        secret = decrypt_credential(account.app_secret_enc, account.tenant_id)
        token = get_access_token(account.tenant_id, account.id, account.app_id, secret)
    except Exception as exc:  # noqa: BLE001
        return [_result(account, article, False, str(exc)) for article in articles]

    results: list[dict] = []
    for start in range(0, len(articles), MAX_BATCH):
        batch = articles[start:start + MAX_BATCH]
        prepared: list[tuple[object, dict | None, str | None]] = []
        for article in batch:
            try:
                prepared.append((article, _article_payload(article, prepare_cover(article, token), token), None))
            except Exception as exc:  # noqa: BLE001
                prepared.append((article, None, str(exc)))

        ready = [(a, media) for a, media, err in prepared if media and not err]
        draft_id = ""
        if ready:
            try:
                draft_id = wx_add_draft(
                    token, [payload for _, payload in ready]
                )
            except Exception as exc:  # noqa: BLE001
                for article, _ in ready:
                    results.append(_result(account, article, False, str(exc)))
                ready = []

        for article, _, err in prepared:
            if err:
                results.append(_result(account, article, False, err))
            elif any(article is a for a, _ in ready):
                results.append(_result(account, article, True, draft_id=draft_id))
    return results
