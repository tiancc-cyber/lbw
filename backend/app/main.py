"""内容运营平台后端入口。"""
from __future__ import annotations

from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from .api import articles, auth, deploys, distribute, files, knowledge, media, platform, site, social, tenant_users, wechat
from .config import settings
from .database import init_db
from .services.deploy_service import retry_failed_tasks

_scheduler: BackgroundScheduler | None = None


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _scheduler
    init_db()
    _scheduler = BackgroundScheduler()
    _scheduler.add_job(retry_failed_tasks, "interval", minutes=1, id="retry-deploys", replace_existing=True)
    _scheduler.start()
    try:
        yield
    finally:
        if _scheduler:
            _scheduler.shutdown(wait=False)


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan,
              openapi_url=None if settings.production else "/openapi.json")
if not settings.production:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

if settings.production:
    @app.exception_handler(RequestValidationError)
    async def invalid_input(request: Request, exc: RequestValidationError):
        # 生产响应不回显密码、令牌、上传内容或整份原始表单。
        errors = exc.errors()
        fields = {str(e["loc"][-1]) for e in errors if e.get("loc")}
        message = "请核对必填项及输入格式"
        if fields & {"new_password", "password"} and request.url.path != "/api/auth/login":
            message = "新密码至少 12 个字符，最多 72 字节"
        return JSONResponse(status_code=422, content={"detail": message})


app.include_router(auth.router)
app.include_router(platform.router)
app.include_router(articles.router)
app.include_router(site.router)
app.include_router(deploys.router)
app.include_router(tenant_users.router)
app.include_router(files.router)
app.include_router(knowledge.router)
app.include_router(wechat.router)
app.include_router(social.router)
app.include_router(distribute.router)

app.include_router(media.router)


@app.get("/health")
def health() -> dict:
    if settings.production:
        return {"status": "ok"}
    return {"status": "ok", "driver": settings.storage_driver, "deploy": settings.deploy_driver}
