"""部署任务查询与重试。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..core.deps import require_role
from ..database import get_db
from ..models.entities import DeployTask
from ..schemas.dto import DeployTaskOut
from ..services.deploy_service import execute_deploy

router = APIRouter(prefix="/api/deploys", tags=["deploys"])


@router.get("", response_model=list[DeployTaskOut])
def list_deploys(db: Session = Depends(get_db), ctx: dict = Depends(require_role("owner", "admin", "editor", "viewer"))):
    return db.query(DeployTask).order_by(DeployTask.id.desc()).limit(50).all()


@router.post("/{task_id}/retry", response_model=DeployTaskOut)
def retry_deploy(
    task_id: int,
    db: Session = Depends(get_db),
    ctx: dict = Depends(require_role("owner", "admin")),
):
    task = db.query(DeployTask).filter(DeployTask.id == task_id).first()
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    db.commit()  # 释放重试前的读快照，执行器使用独立连接。
    execute_deploy(task_id, ctx["tenant_id"])
    db.refresh(task)
    return task
