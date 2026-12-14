"""多租户隔离与凭据加密测试。"""
from __future__ import annotations

import base64

import pytest

from app.config import settings
from app.core.security import decrypt_credential, encrypt_credential
from app.database import Base, SessionLocal, engine, init_db
from app.models.entities import NewsArticle


@pytest.fixture(autouse=True)
def _db():
    init_db()
    with SessionLocal() as db:
        db.query(NewsArticle).delete()
        db.commit()
    yield
    with SessionLocal() as db:
        db.query(NewsArticle).delete()
        db.commit()


def test_cross_tenant_query_returns_empty():
    with SessionLocal() as db:
        db.info["tenant_id"] = 1
        db.add(NewsArticle(tenant_id=1, slug="a1", title="租户一", body_md="正文", status=1))
        db.add(NewsArticle(tenant_id=2, slug="b1", title="租户二", body_md="正文", status=1))
        db.commit()

    with SessionLocal() as db:
        db.info["tenant_id"] = 1
        assert [a.title for a in db.query(NewsArticle).all()] == ["租户一"]
    with SessionLocal() as db:
        db.info["tenant_id"] = 2
        assert [a.title for a in db.query(NewsArticle).all()] == ["租户二"]
    with SessionLocal() as db:
        db.info["tenant_id"] = 999
        assert db.query(NewsArticle).all() == []


def test_credential_cannot_be_decrypted_by_other_tenant(monkeypatch):
    monkeypatch.setattr(settings, "credential_encryption_key", base64.urlsafe_b64encode(b"0" * 32).decode())
    cipher = encrypt_credential("ftp-password", 1)
    assert decrypt_credential(cipher, 1) == "ftp-password"
    with pytest.raises(Exception):
        decrypt_credential(cipher, 2)
