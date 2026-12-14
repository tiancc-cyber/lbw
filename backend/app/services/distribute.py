"""一键分发：把内容投递到多个平台、多个账号。

自身不实现任何平台发布逻辑，只做内容适配 + 调用既有 service（微信公众号 / 抖音图文），
结果汇总给 API；各平台明细仍落在自己的发布历史表里，避免数据重复。

支持两种入口：
- distribute()：一次提交一份内容 + 目标账号（兼容旧调用）
- distribute_items()：内容表格模式，多条内容各自带 targets，一键批量发布
"""
from __future__ import annotations

import html
import threading
from concurrent.futures import ThreadPoolExecutor
import re
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.security import encrypt_credential
from ..storage import get_storage
from ..models.entities import (
    DistributeItem,
    DraftArticle,
    SocialAccount,
    SocialPublishLog,
    WechatAccount,
    WechatPublishLog,
)
from ..services import social_upload, wechat as wechat_service
from .content import render_body
from . import distribution_media as media, verification

_interactive = {
    p: ThreadPoolExecutor(max_workers=3, thread_name_prefix=f"publish-{p}")
    for p in ("douyin", "tencent")
}
_regular = ThreadPoolExecutor(max_workers=4, thread_name_prefix="publish")
_merge_lock = threading.Lock()

# 各平台内容规则：校验按「已选平台」生效，提示文案供前端与后端共用。
# 图文平台（image kind）标题统一 20 字（抖音/小红书/快手网页版规则），视频/文章平台
# 的素材类型与当前图文内容不匹配，不在此硬校验、分发时返回明确失败原因。
TITLE_LIMIT = {"wechat": 64, "douyin": 20, "xiaohongshu": 20, "kuaishou": 20}
DOUYIN_MAX_TAGS = 5
XHS_MAX_TAGS = 10  # 小红书话题上限（sau 端超限自动截断）
LABELS = {"wechat": "微信公众号", "douyin": "抖音", "xiaohongshu": "小红书", "kuaishou": "快手"}


def platform_label(platform: str) -> str:
    if platform in LABELS:
        return LABELS[platform]
    try:
        return social_upload.platform_meta(platform)["label"]
    except social_upload.SocialUploadError:
        return platform


def validate_for_targets(title: str, image_keys: list[str], tags: list[str], targets: list[dict]) -> None:
    """按所选平台校验内容规则，不满足抛 ValueError（供 API 转 400）。

    规则分层：
    - 平台合法性：wechat + social_upload.PLATFORMS 全集，未知平台直接拒绝
    - 图文平台（douyin/xiaohongshu/kuaishou）：标题、图片、话题硬校验
    - 视频、文章的专属字段由 distribution_media.validate_media 校验
    """
    if not title.strip():
        raise ValueError("请填写标题")
    if len(",".join(tags)) > 200:
        raise ValueError("话题总长度不能超过 200 字")
    platforms = {str(t.get("platform")) for t in targets if isinstance(t, dict)}
    for platform in platforms:
        if platform == "wechat":
            continue
        try:
            social_upload.platform_meta(platform)
        except social_upload.SocialUploadError as exc:
            raise ValueError(str(exc)) from exc
    if "wechat" in platforms and len(title) > TITLE_LIMIT["wechat"]:
        raise ValueError(f"微信公众号标题最多 {TITLE_LIMIT['wechat']} 字")
    image_platforms = [p for p in platforms if p in ("douyin", "xiaohongshu", "kuaishou")]
    for platform in image_platforms:
        label = platform_label(platform)
        if len(title) > TITLE_LIMIT[platform]:
            raise ValueError(f"{label}标题最多 {TITLE_LIMIT[platform]} 字")
        if not image_keys:
            raise ValueError(f"{label}图文至少需要一张图片")
        max_tags = DOUYIN_MAX_TAGS if platform == "douyin" else XHS_MAX_TAGS if platform == "xiaohongshu" else None
        if max_tags and len(tags) > max_tags:
            raise ValueError(f"{label}话题最多 {max_tags} 个")
    # 定时时间：图文平台统一校验
    for t in targets:
        if not isinstance(t, dict):
            continue
        if t.get("platform") in ("douyin", "xiaohongshu", "kuaishou") and t.get("publish_at"):
            try:
                social_upload.normalize_publish_at(t["publish_at"])
            except social_upload.SocialUploadError as exc:
                raise ValueError(str(exc)) from exc


def render_content(body: str, body_format: str = "md") -> str:
    """把正文原文渲染成 HTML：markdown 走净化渲染，html 原样保留。"""
    if body_format == "md":
        return render_body(body)
    return body


def html_to_text(value: str) -> str:
    """把公众号 HTML 正文转成抖音可用的纯文本。"""
    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", value, flags=re.I | re.S)
    text = re.sub(r"<br\s*/?>|</p>|</div>|</li>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    return html.unescape(text).strip()


def douyin_title(title: str) -> str:
    return title[:20]


def failure_text(value: str | None, fallback: str) -> str:
    """外部工具偶尔只返回失败状态不返回原因，给页面一个可展示的说明。"""
    text = (value or "").strip()
    return text or fallback


def split_targets(targets: list[dict]) -> dict[str, list[int]]:
    """把 [{platform, account_id}] 按平台分组成 {platform: [account_id]}，去重。"""
    grouped: dict[str, list[int]] = {}
    for t in targets or []:
        if not isinstance(t, dict):
            continue
        platform = t.get("platform")
        account_id = t.get("account_id")
        if not isinstance(account_id, int) or not platform:
            continue
        ids = grouped.setdefault(str(platform), [])
        if account_id not in ids:
            ids.append(account_id)
    return grouped


def image_schedules(targets: list[dict]) -> dict[int, str]:
    """把支持定时的社交账号按 account_id 汇总；无时间的目标不进字典。"""
    result: dict[int, str] = {}
    for t in targets or []:
        if not isinstance(t, dict):
            continue
        platform = t.get("platform")
        if not platform or platform == "wechat":
            continue
        try:
            if platform != "tencent" and social_upload.platform_meta(platform)["kind"] != "image":
                continue
        except social_upload.SocialUploadError:
            continue
        account_id = t.get("account_id")
        publish_at = t.get("publish_at")
        if isinstance(account_id, int) and publish_at:
            result[account_id] = str(publish_at)
    return result


def _dispatch(
    db: Session,
    ctx: dict,
    *,
    title: str,
    body_html: str,
    digest: str | None,
    image_keys: list[str],
    tags: list[str],
    wechat_account_ids: list[int],
    social_targets: dict[str, list[int]] | None = None,
    legacy_douyin_account_ids: list[int] | None = None,
    media_targets: list[dict] | None = None,
    body_format: str = "md",
    cover_key: str | None = None,
    publish_at_map: dict[int, str] | None = None,
) -> list[dict]:
    """把一份内容发到指定账号，返回结果矩阵；不 commit。

    social_targets：{platform: [account_id]}，支持全部社交平台；
    legacy_douyin_account_ids：兼容旧调用（仅抖音）。
    """
    tenant_id = ctx["tenant_id"]
    results: list[dict] = []
    now = datetime.utcnow()
    body_html = render_content(body_html, body_format)
    targets = dict(social_targets or {})
    if legacy_douyin_account_ids:
        ids = targets.setdefault("douyin", [])
        for aid in legacy_douyin_account_ids:
            if aid not in ids:
                ids.append(aid)

    # ===== 微信公众号：临时构造文章对象，走既有 publish_to_account =====
    if wechat_account_ids:
        accounts = list(db.scalars(
            select(WechatAccount).where(
                WechatAccount.id.in_(wechat_account_ids),
                WechatAccount.tenant_id == tenant_id,
                WechatAccount.status == 1,
                WechatAccount.deleted_at.is_(None),
            )
        ).all())
        for missing in set(wechat_account_ids).difference(a.id for a in accounts):
            results.append({"platform": "wechat", "account_id": missing, "account_name": f"公众号#{missing}",
                            "success": False, "error": "公众号不存在、已停用或不属于当前平台"})
        article = DraftArticle(
            tenant_id=tenant_id,
            title=title[:200],
            author="",
            digest=(digest or "")[:120],
            content_html=body_html + "".join(
                f'<p><img src="{html.escape(get_storage().url(key))}"></p>'
                for key in image_keys if get_storage().url(key) not in body_html
            ),
            cover_key=cover_key or (image_keys[0] if image_keys else None),
            status=1,
            created_by=ctx["user_id"],
        )
        if ctx.get("background"):
            db.commit()  # 网络请求期间不占用数据库连接或 SQLite 写锁
        db.add(article)
        for account in accounts:
            try:
                items = wechat_service.publish_to_account(account, [article])
            except Exception as exc:  # noqa: BLE001
                items = [{"success": False, "error": str(exc), "draft_media_id": ""}]
            db.flush()
            for item in items:
                success = bool(item.get("success") and item.get("draft_media_id"))
                error = (
                    failure_text(item.get("error"), "公众号发布失败但未返回具体原因，请查看发布历史")
                    if not success else None
                )
                results.append({
                    "platform": "wechat",
                    "account_id": account.id,
                    "account_name": account.name,
                    "success": success,
                    "error": error,
                    "detail": f"草稿 media_id={item['draft_media_id']}" if item.get("draft_media_id") else None,
                })
                db.add(WechatPublishLog(
                    tenant_id=tenant_id,
                    article_id=article.id,
                    article_title=article.title,
                    account_id=account.id,
                    account_name=account.name,
                    success=1 if success else 0,
                    error=error,
                    draft_media_id=item.get("draft_media_id") or None,
                    created_by=ctx["user_id"],
                    created_at=now,
                ))
        succeeded = sum(1 for r in results if r["success"] and r["platform"] == "wechat")
        article.publish_status = (
            "published" if succeeded == len(wechat_account_ids) else "partial" if succeeded else "failed"
        )
        article.published_at = now if succeeded else None
        article.publish_count = succeeded

    options = {(t["platform"], t["account_id"]): t for t in media_targets or []}
    note = html_to_text(body_html)
    for platform, ids in targets.items():
        if not ids:
            continue
        accounts = {a.id: a for a in db.scalars(
            select(SocialAccount).where(
                SocialAccount.id.in_(ids), SocialAccount.tenant_id == tenant_id,
                SocialAccount.platform == platform, SocialAccount.status == 1,
                SocialAccount.deleted_at.is_(None),
            )
        )}
        if ctx.get("background"):
            db.commit()
        label = platform_label(platform)
        kind = social_upload.platform_meta(platform)["kind"]
        for aid in ids:
            account = accounts.get(aid)
            name = account.name if account else f"{label}#{aid}"
            publish_at = (publish_at_map or {}).get(aid)
            error = detail = None
            is_album = platform == "tencent" and options.get((platform, aid), {}).get("mode") == "image"
            try:
                if not account:
                    raise ValueError(f"{label}账号不存在、已停用或不属于当前平台")
                target = options.get((platform, aid), {})
                if kind != "image" and not target.get("mode"):
                    material = "视频" if kind == "video" else "文章"
                    raise ValueError(f"{label}需要{material}发布设置，请编辑内容后重新选择账号")
                if not account.cookie_enc or account.cookie_status == "invalid":
                    raise ValueError(f"请先在「平台配置 → {label}」登录该账号")
                with verification.delivery(ctx, ctx.get("item_id"), title, account):
                    if kind == "image":
                        if len(note) > 2000:
                            raise ValueError(f"{label}正文超过 2000 字，请缩短后分发")
                        outcome = social_upload.publish_note(account, title, note, image_keys, tags, publish_at=publish_at)
                        detail = f"{len(image_keys)} 张图片" + (f" · 定时 {publish_at}" if publish_at else "")
                    else:
                        outcome = media.publish_media(account, target, title, body_html, note, image_keys, tags)
                        detail = (f"图文已提交 · {len(image_keys)} 张图片" if is_album else
                                  "视频已提交" if kind == "video" else "文章已提交")
                        if platform == "tencent" and publish_at:
                            detail = ("图文" if is_album else "视频") + "定时已提交"
                if outcome.get("cookie_text"):
                    account.cookie_enc = encrypt_credential(outcome["cookie_text"], tenant_id)
                if outcome.get("success") is True:
                    account.cookie_status = "valid"
                    account.last_check_at = datetime.utcnow()
                else:
                    error = failure_text(outcome.get("error"), f"{label}未确认提交，请核对平台记录")
                    if "cookie is missing or expired" in error.lower() or "登录态失效" in error:
                        account.cookie_status = "invalid"
            except Exception as exc:
                error = failure_text(str(exc), f"{label}执行异常，请核对平台记录")
            results.append({
                "platform": platform, "account_id": aid, "account_name": name,
                "success": error is None, "error": error, "publish_at": publish_at,
                "detail": detail if not error else None,
            })
            db.add(SocialPublishLog(
                tenant_id=tenant_id, platform=platform, account_id=aid, account_name=name,
                title=title[:100], note=note or None,
                image_count=0 if kind == "video" and not is_album else len(image_keys),
                tags=",".join(tags) or None, success=int(error is None),
                error=error, created_by=ctx["user_id"],
            ))
    return results


def distribute(
    db: Session,
    ctx: dict,
    *,
    title: str,
    body_html: str,
    digest: str | None,
    image_keys: list[str],
    tags: list[str],
    wechat_account_ids: list[int],
    douyin_account_ids: list[int],
    douyin_publish_at: str | None = None,
) -> dict:
    """兼容旧入口：一次提交一份内容 + 目标账号。"""
    wx, dy = wechat_account_ids, douyin_account_ids
    if not wx and not dy:
        raise ValueError("请至少选择一个平台的账号")
    if dy and not image_keys:
        raise ValueError("抖音图文至少需要一张图片")
    schedule_map = {account_id: douyin_publish_at for account_id in dy} if douyin_publish_at else {}
    results = _dispatch(
        db, ctx, title=title, body_html=body_html, digest=digest,
        image_keys=image_keys, tags=tags,
        wechat_account_ids=wx, social_targets={"douyin": dy},
        publish_at_map=schedule_map,
    )
    db.commit()
    return {"total": len(results), "succeeded": sum(1 for r in results if r["success"]), "results": results}


def pending_targets(item: DistributeItem) -> list[dict]:
    done = {(r["platform"], r["account_id"]) for r in item.last_result or [] if r.get("success")}
    return [t for t in item.targets or [] if (t["platform"], t["account_id"]) not in done]


def distribute_items(db: Session, ctx: dict, items: list[DistributeItem]) -> dict:
    """内容表格模式：逐条按各自 targets 发布，逐条回写状态和提交。"""
    all_results: list[dict] = []
    skipped = 0
    image_kinds = ("douyin", "xiaohongshu", "kuaishou")
    for item in items:
        # 只补投同一版本中未成功的目标。编辑内容或目标时由 API 清空旧结果。
        previous = [r for r in item.last_result or [] if r.get("success")]
        pending = pending_targets(item)
        grouped = split_targets(pending)
        wx_ids = grouped.pop("wechat", [])
        if not wx_ids and not grouped:
            if previous and item.status == "running":
                item.status = "published"
                db.commit()
            skipped += 1  # 没选平台的内容不发
            continue
        try:
            image_targets = [p for p in grouped if p in image_kinds]
            if image_targets and not (item.image_keys or []):
                raise ValueError(f"{platform_label(image_targets[0])}图文至少需要一张图片")
            results = _dispatch(
                db, ctx,
                title=item.title, body_html=item.body_html, digest=item.digest,
                image_keys=item.image_keys or [], tags=item.tags or [],
                wechat_account_ids=wx_ids, social_targets=grouped,
                body_format=item.body_format or "md", cover_key=item.cover_key,
                publish_at_map=image_schedules(pending), media_targets=pending,
            )
            ok = sum(1 for r in results if r["success"])
            item.status = "published" if results and ok == len(results) else "partial" if ok or previous else "failed"
            for r in results:
                r["item_id"] = item.id
                r["item_title"] = item.title
            all_results.extend(results)
        except Exception as exc:  # noqa: BLE001
            item.status = "failed"
            all_results.append({
                "platform": "error", "account_id": 0, "account_name": item.title,
                "success": False, "error": str(exc), "detail": None,
                "item_id": item.id, "item_title": item.title,
            })
        item.last_result = previous + [r for r in all_results if r.get("item_id") == item.id]
        db.commit()
    return {
        "total": len(all_results),
        "succeeded": sum(1 for r in all_results if r["success"]),
        "skipped": skipped,
        "results": all_results,
    }

# 有交互的账号使用单独的工作线程池，等待验证码不会耗尽其他平台的执行名额。
def deliver_account(ctx, jobs):
    from ..database import SessionLocal

    for item_id, target in jobs:
        platform, aid = target["platform"], target["account_id"]
        with SessionLocal() as db:
            db.info["tenant_id"] = ctx["tenant_id"]
            item = db.get(DistributeItem, item_id)
            if not item or item.status != "running":
                continue
            title = item.title
            try:
                results = _dispatch(
                    db, {**ctx, "item_id": item_id, "background": True},
                    title=title, body_html=item.body_html, digest=item.digest,
                    body_format=item.body_format, cover_key=item.cover_key,
                    image_keys=item.image_keys or [], tags=item.tags or [],
                    wechat_account_ids=[aid] if platform == "wechat" else [],
                    social_targets={} if platform == "wechat" else {platform: [aid]},
                    publish_at_map=image_schedules([target]), media_targets=[target],
                )
                result = results[0]
            except Exception:
                db.rollback()
                result = dict(platform=platform, account_id=aid, account_name=platform_label(platform),
                              success=False, error="执行中断，结果未知，请先核对平台记录")
            result.update(item_id=item_id, item_title=title)
            # 只在合并回执时短暂加锁，同一条内容可同时有多个账号等待不同验证。
            with _merge_lock:
                row = db.scalar(select(DistributeItem).where(DistributeItem.id == item_id)
                                .execution_options(populate_existing=True).with_for_update())
                if not row or row.status != "running":
                    db.rollback()
                    continue
                by_target = {(r["platform"], r["account_id"]): r for r in row.last_result or []}
                by_target[(platform, aid)] = result
                keys = list(split_target_keys(row))
                row.last_result = [by_target[k] for k in keys if k in by_target]
                if len(row.last_result) == len(keys):
                    ok = sum(bool(r["success"]) for r in row.last_result)
                    row.status = "published" if ok == len(keys) else "partial" if ok else "failed"
                db.commit()


def split_target_keys(item):
    return dict.fromkeys((t["platform"], t["account_id"]) for t in item.targets or [])


def deliver_batch(ctx, ids):
    from ..database import SessionLocal
    with SessionLocal() as db:
        db.info["tenant_id"] = ctx["tenant_id"]
        groups = {}
        for item_id in ids:
            item = db.get(DistributeItem, item_id)
            if item and item.status == "running":
                for target in pending_targets(item):
                    key = target["platform"], target["account_id"]
                    groups.setdefault(key, []).append((item_id, target))
    futures = []
    for (platform, _), jobs in groups.items():
        pool = _interactive.get(platform, _regular)
        futures.append(pool.submit(deliver_account, ctx, jobs))
    # 例如数据库写入异常时，所有线程收尾后将未收到完整回执的条目标为待核对。
    try:
        for future in futures:
            future.result()
    except Exception:
        from concurrent.futures import wait
        wait(futures)
        with SessionLocal() as db:
            db.info["tenant_id"] = ctx["tenant_id"]
            for item in db.scalars(select(DistributeItem).where(
                DistributeItem.id.in_(ids), DistributeItem.status == "running",
            )):
                item.status = "failed"
                item.last_result = [*(item.last_result or []), {
                    "platform": "error", "account_id": 0, "account_name": "执行异常",
                    "success": False, "error": "部分结果未确认，请先核对平台记录。",
                    "item_id": item.id, "item_title": item.title,
                }]
            db.commit()
        raise
