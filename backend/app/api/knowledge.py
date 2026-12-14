"""企业知识库（GEO 品牌事实库）：企业只能看自己的，超管可跨租户查看与维护。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..core.deps import is_super_admin, require_scope, require_scope_role
from ..database import get_db
from ..models.entities import KnowledgeDoc, Tenant, User
from ..schemas.dto import KnowledgeCreate, KnowledgeOut, KnowledgeUpdate

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])

CATEGORIES = ("公司简介", "菜品信息", "荣誉资质", "产品工艺", "新闻动态", "品牌人物", "其他")


def _doc_out(db: Session, row: KnowledgeDoc) -> KnowledgeOut:
    creator = db.scalar(select(User).where(User.id == row.created_by)) if row.created_by else None
    tenant = db.scalar(
        select(Tenant).execution_options(skip_tenant_filter=True).where(Tenant.id == row.tenant_id)
    )
    return KnowledgeOut.model_validate(row).model_copy(update={
        "created_by_name": creator.display_name if creator else None,
        "tenant_name": tenant.name if tenant else None,
    })


def _get_doc(db: Session, doc_id: int) -> KnowledgeDoc:
    doc = db.scalar(select(KnowledgeDoc).where(KnowledgeDoc.id == doc_id))
    if doc is None:
        raise HTTPException(status_code=404, detail="知识条目不存在")
    return doc


def _clean_keywords(keywords: list[str] | None) -> list[str]:
    if not keywords:
        return []
    cleaned = []
    for kw in keywords:
        kw = (kw or "").strip()
        if kw and kw not in cleaned:
            cleaned.append(kw)
    return cleaned[:20]


@router.get("", response_model=list[KnowledgeOut], summary="知识库列表（企业看自己的，超管可跨租户）")
def list_docs(
    all: bool = Query(default=False, description="超管平台视角：跨全部平台"),
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    category: str | None = Query(default=None),
    keyword: str | None = Query(default=None, description="按标题/关键词/内容模糊搜索"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    stmt = select(KnowledgeDoc)
    if all:
        if not is_super_admin(ctx):
            raise HTTPException(status_code=403, detail="仅平台管理员可查看全部平台知识库")
        stmt = stmt.execution_options(skip_tenant_filter=True)
        if tenant_id is not None:
            stmt = stmt.where(KnowledgeDoc.tenant_id == tenant_id)
    if category:
        stmt = stmt.where(KnowledgeDoc.category == category)
    if keyword:
        like = f"%{keyword.strip()}%"
        stmt = stmt.where(KnowledgeDoc.title.like(like) | KnowledgeDoc.content_md.like(like))
    rows = db.scalars(stmt.order_by(KnowledgeDoc.category, KnowledgeDoc.id.desc())).all()
    return [_doc_out(db, row) for row in rows]


@router.get("/categories", summary="知识条目分类（与前端下拉保持一致）")
def list_categories():
    return {"categories": list(CATEGORIES)}


@router.get("/{doc_id}", response_model=KnowledgeOut, summary="知识条目详情")
def get_doc(
    doc_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope),
):
    return _doc_out(db, _get_doc(db, doc_id))


@router.post("", response_model=KnowledgeOut, status_code=201, summary="新建知识条目")
def create_doc(
    payload: KnowledgeCreate,
    tenant_id: int | None = Query(default=None, description="超管可指定目标平台"),
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role("owner", "admin", "editor")),
):
    doc = KnowledgeDoc(
        tenant_id=ctx["tenant_id"],
        title=payload.title.strip(),
        category=payload.category if payload.category in CATEGORIES else "其他",
        content_md=payload.content_md,
        keywords=_clean_keywords(payload.keywords),
        status=payload.status,
        created_by=ctx["user_id"],
        source="manual",
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return _doc_out(db, doc)


@router.put("/{doc_id}", response_model=KnowledgeOut, summary="编辑知识条目")
def update_doc(
    doc_id: int,
    payload: KnowledgeUpdate,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role("owner", "admin", "editor")),
):
    doc = _get_doc(db, doc_id)
    data = payload.model_dump(exclude_unset=True)
    if "title" in data and data["title"] is not None:
        data["title"] = data["title"].strip()
    if "category" in data and data["category"] is not None and data["category"] not in CATEGORIES:
        data["category"] = "其他"
    if "keywords" in data:
        data["keywords"] = _clean_keywords(data["keywords"])
    for key, value in data.items():
        if value is not None:
            setattr(doc, key, value)
    db.commit()
    db.refresh(doc)
    return _doc_out(db, doc)


@router.delete("/{doc_id}", summary="删除知识条目（软删除）")
def delete_doc(
    doc_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_scope_role("owner", "admin")),
):
    from datetime import datetime

    doc = _get_doc(db, doc_id)
    doc.deleted_at = datetime.utcnow()
    db.commit()
    return {"message": "已删除", "id": doc.id}
