"""显式读事务模拟 MySQL REPEATABLE READ 下的跨连接结果回读。"""
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.api.articles import publish_article, offline_article
from app.api.deploys import retry_deploy
from app.config import settings
from app.database import Base
from app.models.entities import DeployTask, NewsArticle, SiteConfig
from app.services import deploy_service
from conftest import build_fake_site


def test_deploy_results_use_new_snapshot(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/snapshot.db")

    @event.listens_for(engine, "connect")
    def enable_wal(conn, _):
        conn.isolation_level = None
        conn.execute("PRAGMA journal_mode=WAL")

    @event.listens_for(engine, "begin")
    def begin_snapshot(conn):
        conn.exec_driver_sql("BEGIN")

    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    monkeypatch.setattr(deploy_service, "SessionLocal", sessions)
    monkeypatch.setattr(settings, "deploy_local_dir", str(tmp_path / "preview"))
    monkeypatch.setattr(settings, "news_archive_dir", str(tmp_path / "archive"))
    monkeypatch.setattr(deploy_service, "get_deploy_target", deploy_service.LocalDeployTarget)
    root = build_fake_site(tmp_path / "source")
    ctx = {"tenant_id": 1, "user_id": 1}
    with sessions() as db:
        db.info["tenant_id"] = 1
        site = SiteConfig(tenant_id=1, site_name="测试", source_path=str(root))
        article = NewsArticle(tenant_id=1, slug="snapshot", title="测试", body_md="正文")
        db.add_all([site, article])
        db.commit()
        assert publish_article(article.id, db, ctx).status == 3
        task = db.query(DeployTask).one()
        assert task.status == "success"
        task.status = "failed"
        db.commit()
        assert retry_deploy(task.id, db, ctx).status == "success"
        assert offline_article(article.id, db, ctx).status == 4
    engine.dispose()
