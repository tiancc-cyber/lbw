"""抖音图文发布服务：把 social-auto-upload 的 sau CLI 包装成可调用的子进程。

设计原则：
- 不把外部工具代码混进后端，只调用它的 CLI；工具目录、超时全部走配置。
- cookie（Playwright storage_state JSON）加密存在数据库；运行时临时落盘，命令结束后
  回读并重新加密，明文不留在仓库或会话里。
- 所有网络/浏览器动作集中在 run_command，测试可整体 mock。
"""
from __future__ import annotations

import base64
from functools import wraps
import json
import os
import re
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ..config import settings
from . import verification
from .browser_runtime import browser_env
from ..core.security import decrypt_credential, encrypt_credential
from ..storage import get_storage

MAX_IMAGES = 35  # 抖音图文上限，与 sau 代码一致
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 后台上传限制；平台网页版上限 50MB
TITLE_LIMIT = 20  # sau 图文模式校验标题 <= 20 字
SUPPORTED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
LOGIN_TIMEOUT = 240  # 扫码登录最长等待 4 分钟：出码+人扫码+校验收尾；sau 收尾 browser.close() 可能卡死，超时后会采纳已落盘的 cookie
SCHEDULE_FORMAT = "%Y-%m-%d %H:%M"  # 与 sau 的 arguments.SCHEDULE_FORMAT 一致
MIN_SCHEDULE_LEAD = timedelta(hours=2)  # sau validate_publish_date 要求 > 2 小时
MAX_SCHEDULE_LEAD = timedelta(days=14)  # 前端与业务侧上限，避免平台拒绝过远时间

# 分发工具与独立网页适配器共用的平台信息。
# kind: image=图文(upload-note)，video=视频(upload-video)，article=文章(upload-article)。
PLATFORMS: dict[str, dict] = {
    "toutiao":     {"label": "今日头条", "kind": "article", "prefix": "tt", "cli": "toutiao"},
    "douyin":      {"label": "抖音",         "kind": "image",   "prefix": "dy",   "cli": "douyin"},
    "xiaohongshu": {"label": "小红书",       "kind": "image",   "prefix": "xhs",  "cli": "xiaohongshu"},
    "kuaishou":    {"label": "快手",         "kind": "image",   "prefix": "ks",   "cli": "kuaishou"},
    "weibo":       {"label": "微博",         "kind": "video",   "prefix": "wb",   "cli": "weibo"},
    "bilibili":    {"label": "哔哩哔哩",     "kind": "video",   "prefix": "bili", "cli": "bilibili"},
    "tencent":     {"label": "视频号",   "kind": "video",   "prefix": "sph",  "cli": "tencent"},
    "baijiahao":   {"label": "百家号",       "kind": "video",   "prefix": "bjh",  "cli": "baijiahao"},
    "alipay":      {"label": "支付宝生活号", "kind": "video",   "prefix": "ali",  "cli": "alipay"},
    "hupu":        {"label": "虎扑",         "kind": "video",   "prefix": "hp",   "cli": "hupu"},
    "zhihu":       {"label": "知乎",         "kind": "article", "prefix": "zh",   "cli": "zhihu"},
    "xueqiu":      {"label": "雪球",         "kind": "article", "prefix": "xq",   "cli": "xueqiu"},
    "dayu":        {"label": "大鱼号",       "kind": "article",   "prefix": "dyu",  "cli": "dayu"},
    "facebook":        {"label": "Facebook",       "kind": "video", "prefix": "fb",  "cli": "facebook"},
    "facebook-page":   {"label": "Facebook 主页", "kind": "video", "prefix": "fbp", "cli": "facebook-page"},
    "instagram":       {"label": "Instagram",      "kind": "video", "prefix": "ig",  "cli": "instagram"},
    "youtube":         {"label": "YouTube",        "kind": "video", "prefix": "yt",  "cli": "youtube"},
}

# 登录方式：qrcode=页面出二维码、用对应 App 扫；manual=弹出可见 Chrome 手动输账号密码/验证码；
# terminal=需本地交互终端（sau 在非交互环境无法完成）。前端据此决定显示二维码还是操作提示。
LOGIN_KIND: dict[str, str] = {
    "toutiao": "qrcode", "douyin": "qrcode", "xiaohongshu": "qrcode", "kuaishou": "qrcode",
    "weibo": "qrcode", "tencent": "qrcode", "baijiahao": "qrcode",
    "alipay": "qrcode", "hupu": "qrcode",
    "zhihu": "manual", "xueqiu": "manual", "dayu": "manual",
    "facebook": "manual", "facebook-page": "manual", "instagram": "manual",
    "youtube": "manual", "bilibili": "terminal",
}

# 这几个平台的 sau login 子命令不接受 --headed/--headless（追加会报 unrecognized arguments），
# 它们的登录脚本自己使用可见浏览器，不能追加该参数。
LOGIN_NO_HEADED_FLAG = {"zhihu", "xueqiu", "bilibili", "dayu"}

# 各平台添加账号时的专属扩展字段（extra_json）。不在表里的平台只需名称/备注。
# 每项：key=字段名、label=展示名、placeholder=输入提示、help=说明。
# 后端按此白名单过滤前端提交的 extra，前端按此渲染专属表单项。
ACCOUNT_EXTRA_FIELDS: dict[str, list[dict]] = {
    "xueqiu": [{
        "key": "expected_name", "label": "期望昵称", "required": False,
        "placeholder": "选填：登录后校验页头昵称与此一致，不匹配会登录失败，防止登错账号；留空跳过校验",
        "help": "sau 登录雪球后会读取页头昵称，与期望昵称比对",
    }],
    "dayu": [{
        "key": "expected_name", "label": "期望昵称", "required": False,
        "placeholder": "选填：登录后校验登录主体昵称与此一致，不匹配会登录失败；留空跳过校验",
        "help": "sau 登录大鱼号后会校验登录主体与期望昵称",
    }],
}


def account_extra_fields(platform: str) -> list[dict]:
    """某平台允许的账号扩展字段定义（白名单顺序）。"""
    return ACCOUNT_EXTRA_FIELDS.get(platform, [])


def normalize_account_extra(platform: str, extra: dict | None) -> dict | None:
    """按平台白名单过滤扩展字段，去掉空值；无有效字段时返回 None。"""
    allowed = {f["key"] for f in account_extra_fields(platform)}
    cleaned = {
        str(k).strip(): str(v).strip()
        for k, v in (extra or {}).items()
        if str(k).strip() in allowed and str(v or "").strip()
    }
    return cleaned or None


def platform_meta(platform: str) -> dict:
    meta = PLATFORMS.get(platform)
    if not meta:
        raise SocialUploadError(f"不支持的平台：{platform}")
    return meta

# 扫码会话：account_id -> {status, qrcode(data url), error, updated_at}
# 登录进程在后台线程里跑，前端轮询状态；进程结束即把 cookie 收回加密入库。
_login_sessions: dict[int, dict] = {}
_login_processes: dict[int, subprocess.Popen] = {}
_login_lock = threading.Lock()


class SocialUploadError(RuntimeError):
    """参数、cookie 或子进程失败，错误信息可直接展示给用户。"""


def tool_root() -> Path:
    return settings.path(settings.social_upload_root).resolve()


def build_account_key(tenant_id: int, local_key: str) -> str:
    """给本地 account_name 加租户前缀，避免不同租户的 cookie 文件互相覆盖。"""
    return f"t{tenant_id}_{local_key}"


def generate_local_key(platform: str = "douyin") -> str:
    """自动生成 sau 账号标识：平台前缀 + 时间便于识别 + 随机串避免同秒撞号。"""
    prefix = platform_meta(platform)["prefix"]
    return f"{prefix}_{datetime.utcnow():%Y%m%d%H%M%S}_{secrets.token_hex(4)}"


def cookie_file(account_key: str, platform: str = "douyin") -> Path:
    cli = platform_meta(platform)["cli"]
    return tool_root() / "cookies" / f"{cli}_{account_key}.json"


def sau_command() -> str:
    if settings.social_upload_cmd:
        return settings.social_upload_cmd
    root = tool_root()
    candidates = (
        root / ".venv" / "Scripts" / "sau.exe",
        root / ".venv" / "bin" / "sau",
        root / "venv" / "Scripts" / "sau.exe",
        root / "venv" / "bin" / "sau",
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return "sau"


def venv_python() -> str:
    """sau 所在 venv 的 python：patchright/chromium 都装在里面，登录脚本要用它跑。"""
    sau = Path(shutil.which(sau_command()) or sau_command())
    candidates = (
        sau.parent / "python.exe",  # Windows: .venv/Scripts
        sau.parent / "python",
        sau.parent.parent / "bin" / "python",  # Linux: .venv/bin
        tool_root() / ".venv" / "Scripts" / "python.exe",
        tool_root() / ".venv" / "bin" / "python",
    )
    for candidate in candidates:
        if candidate.exists():
            return str(candidate)
    return "python"


LOGIN_SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "douyin_login.py"


CHANNELS_SCRIPT = LOGIN_SCRIPT.with_name("channels_login.py")
TOUTIAO_SCRIPT = LOGIN_SCRIPT.with_name("toutiao.py")
QR_SCRIPTS = {"tencent": CHANNELS_SCRIPT, "toutiao": TOUTIAO_SCRIPT}


def run_command(cmd: list[str], cwd: Path, timeout: int) -> dict:
    """唯一的外部进程入口，测试时整体替换即可，不需要真的装浏览器。"""
    try:
        if cmd[1:3] == ["toutiao", "upload-article"]:
            cmd = [venv_python(), str(TOUTIAO_SCRIPT), *cmd[2:]]
        if verification.enabled(cmd):
            return verification.run(venv_python(), cmd, cwd, timeout)
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=browser_env(),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise SocialUploadError(f"外部命令超时（{timeout} 秒），结果未知，请核对平台记录后再操作") from exc
    except OSError as exc:
        raise SocialUploadError(
            f"无法运行 sau 命令：{cmd[0]}。请检查 SOCIAL_UPLOAD_ROOT / SOCIAL_UPLOAD_CMD 配置"
        ) from exc
    return {"returncode": proc.returncode, "stdout": proc.stdout or "", "stderr": proc.stderr or ""}


def run_login_command(
    cmd: list[str],
    cwd: Path,
    timeout: int,
    *,
    account_id: int,
    generation: int,
) -> dict:
    """扫码登录专用进程：保存 Popen 句柄，支持「刷新二维码」时终止旧进程。

    输出重定向到临时文件而非 PIPE：patchright 启动的 Chromium 会继承 stdout/stderr，
    用 PIPE 时浏览器子进程不退出会让 communicate() 永远读不到 EOF，卡住 worker 线程
    （表现为脚本进程没了、状态却一直 running）。写文件则主进程退出即可收尾。
    """
    out_path = tempfile.NamedTemporaryFile(
        mode="w+b", prefix="sau-login-out-", suffix=".log", delete=False
    )
    err_path = tempfile.NamedTemporaryFile(
        mode="w+b", prefix="sau-login-err-", suffix=".log", delete=False
    )
    try:
        with _login_lock:
            # 刷新时旧线程可能还在启动，不能让它覆盖新进程句柄。
            if _login_sessions.get(account_id, {}).get("generation", generation) != generation:
                raise SocialUploadError("登录会话已刷新")
            proc = subprocess.Popen(
                cmd,
                cwd=str(cwd),
                env=browser_env(),
                stdout=out_path,
                stderr=err_path,
                stdin=subprocess.DEVNULL,
            )
            _login_processes[account_id] = proc
    except (OSError, SocialUploadError) as exc:
        for handle in (out_path, err_path):
            handle.close()
            Path(handle.name).unlink(missing_ok=True)
        if isinstance(exc, SocialUploadError):
            raise
        raise SocialUploadError(
            "找不到登录命令，请检查 SOCIAL_UPLOAD_ROOT / SOCIAL_UPLOAD_CMD 配置"
        ) from exc
    finally:
        out_path.close()
        err_path.close()
    try:
        proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        proc.kill()
        proc.wait(timeout=3)
        for handle in (out_path, err_path):
            Path(handle.name).unlink(missing_ok=True)
        raise SocialUploadError(f"扫码登录超时（{timeout} 秒），请点「刷新二维码」重试") from exc
    finally:
        with _login_lock:
            if _login_processes.get(account_id) is proc:
                _login_processes.pop(account_id, None)
    def _read(path) -> str:
        try:
            return Path(path.name).read_text(encoding="utf-8", errors="replace")
        except OSError:
            return ""
    stdout, stderr = _read(out_path), _read(err_path)
    for handle in (out_path, err_path):
        try:
            Path(handle.name).unlink(missing_ok=True)
        except OSError:
            pass
    result = {"returncode": proc.returncode, "stdout": stdout, "stderr": stderr}
    if result["returncode"] != 0:
        raise SocialUploadError(_login_error(result))
    return result


def _login_error(result: dict) -> str:
    """浏览器日志可能含二维码、路径和调用栈，登录接口仅返回操作提示。"""
    detail = (result.get("stderr") or "") + (result.get("stdout") or "")
    if "Connection closed while reading from the driver" in detail or "Connection.init" in detail:
        return "浏览器驱动启动失败。请刷新二维码，若仍失败，请管理员运行分发环境自检。"
    if "Executable doesn't exist" in detail or "No module named" in detail:
        return "缺少浏览器或登录组件，请管理员检查分发环境并安装 Chromium。"
    if "Missing X server" in detail or "without having a XServer" in detail:
        return "服务器没有可用的图形界面，请管理员配置无头登录模式。"
    if "net::ERR_" in detail or "Page.goto" in detail:
        return "无法打开平台登录页，请检查服务器网络后刷新二维码。"
    if "qr_expired" in detail:
        return "扫码已取消或二维码已过期，请重新扫码。"
    if "toutiao_timeout" in detail:
        return "头条号工作台未能加载，请检查账号是否已完成入驻或需要验证。"
    if "workspace_timeout" in detail:
        return "视频号助手工作台加载超时，未保存本次登录。请检查网络后重新扫码。"
    if "invalid_session" in detail:
        return "未能确认视频号登录态，请在微信确认账号授权后重新扫码。"
    if "qr_missing" in detail:
        return "未获取到二维码，请刷新重试，或在弹出的登录窗口查看平台提示。"
    if result.get("returncode") == 2 or "hard_timeout" in detail:
        return "登录超时，请重新登录。"
    return "未能完成登录，请重试。若持续失败，请管理员检查登录组件。"


def stop_login_process(account_id: int) -> None:
    """终止正在跑的登录进程（连带 Chromium 子进程），避免刷新后多个浏览器抢同一个二维码文件。"""
    with _login_lock:
        proc = _login_processes.pop(account_id, None)
    if proc is None or proc.poll() is not None:
        return
    if os.name == "nt":  # terminate 只杀 python 不杀浏览器子进程，用 taskkill 杀进程树
        subprocess.run(
            ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
            capture_output=True, check=False,
        )
    else:
        proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3)


def validate_cookie_json(text: str, platform: str = "douyin") -> str:
    try:
        payload = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SocialUploadError("cookie 文件不是合法 JSON（需要 Playwright storage_state 格式）") from exc
    if not isinstance(payload, dict) or not isinstance(payload.get("cookies"), list):
        raise SocialUploadError("cookie JSON 缺少 cookies 数组")
    cookies = [c for c in payload["cookies"] if isinstance(c, dict) and c.get("value")]
    if not cookies:
        raise SocialUploadError("cookie JSON 中没有有效 cookie，请先重新扫码登录")
    # 抖音用 sessionid 作为登录态标志；其他平台只要有非空 cookie 即可（各自的
    # 有效性由 sau check 判定），避免把抖音专有字段强加给别的平台。
    if platform == "douyin" and not any(c.get("name") == "sessionid" for c in cookies):
        raise SocialUploadError("cookie JSON 中没有有效的 sessionid，请先重新扫码登录")
    return text


def stage_cookie(account, account_key: str, platform: str | None = None) -> Path:
    platform = platform or getattr(account, "platform", "douyin")
    if not account.cookie_enc:
        raise SocialUploadError("该账号尚未配置登录态 cookie")
    text = decrypt_credential(account.cookie_enc, account.tenant_id)
    path = cookie_file(account_key, platform)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", opener=lambda name, flags: os.open(name, flags, 0o600)) as stream:
        stream.write(text)
    return path


def capture_cookie(account_key: str, platform: str = "douyin") -> str | None:
    """命令结束后把可能被刷新的 cookie 收回；无论校验结果如何都清理明文。"""
    path = cookie_file(account_key, platform)
    if not path.exists():
        return None
    try:
        return validate_cookie_json(path.read_text(encoding="utf-8"), platform)
    except (OSError, UnicodeError) as exc:
        raise SocialUploadError("读取登录态失败，请重新登录") from exc
    finally:
        path.unlink(missing_ok=True)


def clear_cookie_file(account_key: str, platform: str = "douyin") -> None:
    path = cookie_file(account_key, platform)
    if path.exists():
        path.unlink()


# ===== 扫码登录 =====
def qrcode_files(account_key: str, platform: str = "douyin") -> list[Path]:
    """sau 把二维码写成 cookies/{cli}_{key}_{suffix}_login_qrcode_{timestamp}.png。

    各平台 suffix 不同（login_qrcode / xhs_login_qrcode / ks_login_qrcode /
    tencent_login_qrcode），用通配覆盖。
    """
    directory = tool_root() / "cookies"
    if not directory.exists():
        return []
    cli = platform_meta(platform)["cli"]
    if platform == "hupu":
        # 虎扑使用 QQ 授权，文件名固定，没有时间戳。
        path = directory / f"{cli}_{account_key}_qq_qrcode.png"
        return [path] if path.is_file() else []
    return sorted(directory.glob(f"{cli}_{account_key}_*login_qrcode_*.png"))


def current_qrcode(account_key: str, platform: str = "douyin") -> str | None:
    """把最新的二维码 PNG 转成 data URL，直接给前端 <img> 显示。"""
    files = qrcode_files(account_key, platform)
    if not files:
        return None
    try:
        data = base64.b64encode(files[-1].read_bytes()).decode("ascii")
        return f"data:image/png;base64,{data}"
    except OSError:
        return None


def _login_command(account_key: str, platform: str, extra: dict | None = None) -> list[str]:
    """抖音、视频号和今日头条使用独立的扫码状态检测，其余使用 sau 原生 login。"""
    cli = platform_meta(platform)["cli"]
    headless = "1" if os.getenv("DOUYIN_LOGIN_HEADLESS") == "1" else "0"
    if platform == "douyin":
        return [
            venv_python(), str(LOGIN_SCRIPT),
            "--account-file", str(cookie_file(account_key, platform)),
            "--timeout", str(max(60, LOGIN_TIMEOUT - 15)),
        ]
    if platform in QR_SCRIPTS:
        return [venv_python(), str(QR_SCRIPTS[platform]), "login", "--account", account_key,
                "--headless" if os.getenv(platform.upper() + "_LOGIN_HEADLESS", "1" if platform == "toutiao" else headless) == "1" else "--headed"]
    # sau 原生登录：有头扫码，cookie 由 sau 自己写到 cookies/{cli}_{key}.json
    cmd = [sau_command(), cli, "login", "--account", account_key]
    # 知乎/雪球/B站的 login 子命令不接受 --headed/--headless，追加会直接报参数错误；
    # 它们的登录脚本自己使用可见浏览器。其余平台显式有头，避免无头被风控。
    if platform not in LOGIN_NO_HEADED_FLAG:
        cmd.append("--headless" if headless == "1" else "--headed")
    # 平台专属字段：雪球/大鱼号的期望昵称校验（防登错号）
    extra = normalize_account_extra(platform, extra) or {}
    if extra.get("expected_name"):
        cmd.extend(["--expected-name", extra["expected_name"]])
    return cmd


def _login_worker(account_id: int, account_key: str, generation: int = 1, runner=None, platform: str = "douyin", extra: dict | None = None) -> None:
    """由登录线程持久化登录态。关掉弹窗或切换页面不会丢失已完成的登录。"""
    from ..database import SessionLocal
    from ..models.entities import SocialAccount

    with _login_lock:
        session = _login_sessions.setdefault(account_id, {
            "status": "running", "generation": generation, "error": None,
        })
        if session.get("generation") != generation:
            return

    try:
        with _login_lock:
            if _login_sessions.get(account_id) is not session:
                return
            clear_cookie_file(account_key, platform)
            if platform in QR_SCRIPTS:
                cookie_file(account_key, platform).with_suffix(".phase").unlink(missing_ok=True)
            for stale in qrcode_files(account_key, platform):
                stale.unlink(missing_ok=True)
        try:
            (runner or run_login_command)(
                _login_command(account_key, platform, extra),
                cwd=tool_root(), timeout=LOGIN_TIMEOUT,
                account_id=account_id, generation=generation,
            )
        except SocialUploadError as exc:
            # 浏览器收尾可能超时，只有此时允许回收已经成功写出的登录态。
            if not isinstance(exc.__cause__, subprocess.TimeoutExpired) or not cookie_file(account_key, platform).exists():
                raise
        with _login_lock:
            if _login_sessions.get(account_id) is not session:
                return
            text = capture_cookie(account_key, platform)
            if not text:
                raise SocialUploadError("登录流程结束但未生成登录态，请重试")
            with SessionLocal() as db:
                account = db.get(SocialAccount, account_id)
                if (not account or account.deleted_at or account.account_key != account_key
                        or account.platform != platform or account.status != 1):
                    raise SocialUploadError("登录账号已变更、停用或删除")
                account.cookie_enc = encrypt_credential(text, account.tenant_id)
                account.cookie_status = "valid"
                account.last_login_at = datetime.utcnow()
                db.commit()
            session.update(status="success", error=None)
    except Exception as exc:
        with _login_lock:
            if _login_sessions.get(account_id) is session:
                error = str(exc)[:1000] if isinstance(exc, SocialUploadError) else "登录态保存失败，请检查服务配置"
                session.update(status="failed", error=error)
                clear_cookie_file(account_key, platform)
    finally:
        with _login_lock:
            if _login_sessions.get(account_id) is session:
                if platform in QR_SCRIPTS:
                    cookie_file(account_key, platform).with_suffix(".phase").unlink(missing_ok=True)
                for image in qrcode_files(account_key, platform):
                    image.unlink(missing_ok=True)


def start_login(account, force: bool = False) -> dict:
    """发起扫码登录；force=True 会终止旧进程并生成新二维码。"""
    account_id = int(account.id)
    platform = getattr(account, "platform", "douyin")
    with _login_lock:
        if account.account_key in _account_locks and _account_locks[account.account_key].locked():
            raise SocialUploadError("账号正在检查或分发，请稍后再登录")
        session = _login_sessions.get(account_id)
        if session and session.get("status") == "running" and not force:
            return dict(session)
        generation = int(session.get("generation", 0)) + 1 if session else 1
        _login_sessions[account_id] = {
            "status": "running",
            "generation": generation,
            "error": None,
            "started_at": datetime.utcnow().isoformat(),
        }
    stop_login_process(account_id)
    thread = threading.Thread(
        target=_login_worker,
        args=(account_id, account.account_key, generation),
        kwargs={"platform": platform, "extra": getattr(account, "extra_json", None) or {}},
        daemon=True,
    )
    thread.start()
    return dict(_login_sessions[account_id])


def login_status(account_id: int, account_key: str, platform: str = "douyin") -> dict:
    """查询扫码进度；二维码 PNG 由 sau 实时落盘，这里现读现传，登录后 PNG 会自动删除。"""
    with _login_lock:
        session = dict(_login_sessions.get(account_id, {"status": "idle", "cookie_text": None}))
    session.pop("cookie_text", None)  # 绝不下发到前端
    phase = None
    if platform in QR_SCRIPTS and session["status"] == "running":
        try:
            phase = cookie_file(account_key, platform).with_suffix(".phase").read_text()
        except FileNotFoundError:
            pass
    qrcode = current_qrcode(account_key, platform) if not phase and session["status"] == "running" else None
    session["qrcode"] = qrcode
    files = qrcode_files(account_key, platform) if qrcode else []
    label = platform_meta(platform)["label"]
    kind = LOGIN_KIND.get(platform, "qrcode")
    session["login_kind"] = kind
    if kind == "manual":
        # 账密类：sau 在可见 Chrome 里等用户手动输入账号密码/验证码，页面不会落二维码。
        session["qrcode_at"] = None
        session["qrcode"] = None
        if session["status"] == "running":
            session["message"] = (
                f"已弹出 Chrome 浏览器窗口，请在窗口里登录{label}（输入账号密码与验证码）。"
                "登录成功后会自动保存，窗口可关闭。"
            )
    elif kind == "terminal":
        session["qrcode_at"] = None
        session["qrcode"] = None
        if session["status"] == "running":
            session["message"] = (
                f"{label}需要本地交互终端扫码，平台页无法代登。"
                f"请在服务器终端执行：sau {platform_meta(platform)['cli']} login --account {account_key}"
            )
    elif phase in {"scanned", "verifying"}:
        app = "今日头条 App" if platform == "toutiao" else "微信"
        session.update(phase=phase, qrcode_at=None,
                       message=f"已扫码，请在{app}确认登录" if phase == "scanned" else (
                           "微信已确认，正在打开视频号助手" if platform == "tencent" else "正在验证头条号登录状态"))
    elif files:
        try:
            session["qrcode_at"] = datetime.fromtimestamp(files[-1].stat().st_mtime).isoformat(timespec="seconds")
        except FileNotFoundError:
            session["qrcode_at"] = None
        app_label = "手机 QQ" if platform == "hupu" else "微信" if platform == "tencent" else label + " App"
        session["message"] = f"二维码已生成，请用{app_label}扫描"
    elif session["status"] == "running":
        session["qrcode_at"] = None
        session["message"] = "正在启动浏览器并获取二维码，通常需要 5–15 秒"
    else:
        session["qrcode_at"] = None
    return session


def submitted(result: dict) -> bool:
    return result["returncode"] == 0 and any(
        re.fullmatch(r"(?:.+ (?:note|video) upload )?submitted(?::.*)?", line.strip(), re.I)
        for line in result["stdout"].splitlines()
    )


def _error_from(result: dict | None, exc: Exception | None = None) -> str:
    """合并 CLI 的 stdout/stderr，尽量把真实失败原因留给页面展示。"""
    if exc:
        return str(exc)
    if not result:
        return "外部命令未返回结果"
    parts: list[str] = []
    for key in ("stderr", "stdout"):
        text = (result.get(key) or "").strip()
        if text and text not in parts:
            parts.append(text)
    detail = "\n".join(parts)
    if "Connection closed while reading from the driver" in detail:
        return "浏览器驱动启动失败，请管理员运行分发环境自检。"
    detail = re.sub(r"https?://[^\s?]+[?][^\s]+", "[链接参数已隐藏]", detail)
    detail = re.sub(r"(?i)(sessionid|access_token|cookie|secret|authorization)([ :=]+)[^\n]+",
                    r"\1\2[已隐藏]", detail)
    detail = detail[-1000:]
    if not detail:
        return f"sau 未确认提交，请先核对平台记录。命令退出码 {result.get('returncode')}，但未输出错误详情"
    return detail


_account_locks: dict[str, threading.Lock] = {}


def exclusive_account(action):
    """同一账号的检查与投递共享临时登录文件，不能同时操作。"""
    @wraps(action)
    def guarded(account, *args, **kwargs):
        key = account.account_key
        with _login_lock:
            lock = _account_locks.setdefault(key, threading.Lock())
            if _login_sessions.get(account.id, {}).get("status") == "running" or not lock.acquire(False):
                raise SocialUploadError("账号正在登录、检查或分发，请稍后再试")
        try:
            return action(account, *args, **kwargs)
        finally:
            try:
                clear_cookie_file(key, account.platform)
            finally:
                lock.release()
    return guarded


@exclusive_account
def check_account(account) -> dict:
    """调用 sau {platform} check；返回是否有效，并回读可能刷新的 cookie。"""
    key = account.account_key
    platform = getattr(account, "platform", "douyin")
    cli = platform_meta(platform)["cli"]
    stage_cookie(account, key, platform)
    result: dict | None = None
    error: str | None = None
    try:
        result = run_command(
            ([venv_python(), str(QR_SCRIPTS[platform])] if platform in QR_SCRIPTS else [sau_command(), cli])
            + ["check", "--account", key],
            cwd=tool_root(),
            timeout=settings.social_check_timeout,
        )
        lines = result["stdout"].strip().lower().splitlines()
        state = lines[-1].strip() if lines else ""
        valid = result["returncode"] == 0 and state == "valid"
        if not valid and state != "invalid":
            error = ("未能确认视频号登录状态，请检查网络后重试" if platform == "tencent" else _error_from(result))
    except SocialUploadError as exc:
        valid, error = False, str(exc)
    cookie_text = None
    try:
        cookie_text = capture_cookie(key, platform)
    except SocialUploadError as exc:
        error = f"{error or ''}；登录态回收失败：{exc}".strip("；")
    return {"success": error is None, "valid": valid, "error": error, "cookie_text": cookie_text}


def prepare_images(image_keys: list[str]) -> list[Path]:
    """把存储 key 读成临时文件，返回可直接传给 --images 的绝对路径。"""
    if not image_keys:
        raise SocialUploadError("至少选择一张图片")
    if len(image_keys) > MAX_IMAGES:
        raise SocialUploadError(f"图文最多支持 {MAX_IMAGES} 张图片")
    storage = get_storage()
    directory = Path(tempfile.mkdtemp(prefix="sau-douyin-"))
    paths: list[Path] = []
    try:
        for index, key in enumerate(image_keys):
            suffix = Path(key).suffix.lower()
            if suffix not in SUPPORTED_IMAGE_EXTS:
                raise SocialUploadError(f"不支持的图片格式：{suffix or key}")
            data = storage.read(key)
            if not data:
                raise SocialUploadError(f"图片内容为空：{key}")
            if len(data) > MAX_IMAGE_BYTES:
                raise SocialUploadError(f"单张图片不能超过 {MAX_IMAGE_BYTES // 1024 // 1024}MB")
            path = directory / f"{index:02d}{suffix}"
            path.write_bytes(data)
            paths.append(path)
    except Exception:
        for path in paths:
            path.unlink(missing_ok=True)
        directory.rmdir()
        raise
    return paths


def normalize_publish_at(value: str | None, *, channels: bool = False) -> str | None:
    """校验并规范化定时时间；空值表示立即发布。"""
    if value is None or not str(value).strip():
        return None
    raw = str(value).strip()
    try:
        target = datetime.strptime(raw, SCHEDULE_FORMAT)
    except ValueError as exc:
        raise SocialUploadError(f"定时时间格式应为 {SCHEDULE_FORMAT}") from exc
    now = datetime.now(timezone(timedelta(hours=8))).replace(tzinfo=None) if channels else datetime.now()
    label = "视频号" if channels else "图文"
    if target <= now + MIN_SCHEDULE_LEAD:
        raise SocialUploadError(f"{label}定时发布至少需要提前 2 小时")
    if target > now + MAX_SCHEDULE_LEAD:
        raise SocialUploadError(f"{label}定时发布最多提前 14 天")
    return target.strftime(SCHEDULE_FORMAT)


@exclusive_account
def publish_note(
    account,
    title: str,
    note: str,
    image_keys: list[str],
    tags: list[str],
    *,
    publish_at: str | None = None,
) -> dict:
    """发布一条图文；返回成功状态、错误原因和回读的 cookie。

    仅 image 类型平台（抖音/小红书/快手）支持；video/article 平台需各自素材类型，
    当前内容模型不适用，明确返回错误而不是误发。
    """
    platform = getattr(account, "platform", "douyin")
    meta = platform_meta(platform)
    label = meta["label"]
    if meta["kind"] != "image":
        return {
            "success": False,
            "error": f"{label}仅支持{meta['kind'] == 'video' and '视频' or '文章'}发布，当前图文内容暂不适用；账号配置与登录态可正常使用",
            "cookie_text": None,
        }
    if len(title) > TITLE_LIMIT:
        raise SocialUploadError(f"{label}图文标题最多 {TITLE_LIMIT} 字")
    if len(tags) > (5 if platform == "douyin" else 10):
        raise SocialUploadError(f"{label}话题数量超限")
    schedule = normalize_publish_at(publish_at)
    image_paths = prepare_images(image_keys)
    try:
        stage_cookie(account, account.account_key, platform)
        cmd = [
            sau_command(), meta["cli"], "upload-note",
            "--account", account.account_key,
            "--images", *[str(path) for path in image_paths],
            "--title", title,
        ]
        # 与扫码登录一致：默认有头运行，避免无头浏览器被风控导致发布页不渲染。
        # 无桌面环境可设 DOUYIN_PUBLISH_HEADLESS=1 退回 sau 默认的无头模式。
        if os.getenv("DOUYIN_PUBLISH_HEADLESS") != "1":
            cmd.append("--headed")
        if note:
            cmd.extend(["--note", note])
        if tags:
            cmd.extend(["--tags", ",".join(tags)])
        if schedule:
            cmd.extend(["--schedule", schedule])
        result: dict | None = None
        error: str | None = None
        try:
            result = run_command(cmd, cwd=tool_root(), timeout=settings.social_upload_timeout)
            success = submitted(result)
            if not success:
                error = _error_from(result)
        except SocialUploadError as exc:
            success, error = False, str(exc)
        cookie_text = None
        try:
            cookie_text = capture_cookie(account.account_key, platform)
        except SocialUploadError as exc:
            error = f"{error or ''}；登录态回收失败：{exc}".strip("；")
        return {"success": success, "error": error, "cookie_text": cookie_text}
    finally:
        for path in image_paths:
            path.unlink(missing_ok=True)
        image_paths[0].parent.rmdir() if image_paths else None
