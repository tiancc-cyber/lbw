"""认证、密码哈希与 FTP 凭据加解密。

AES-256-GCM 以 tenant_id 作为附加认证数据（AAD），密文被挪到别的租户也解不开。
"""
from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from ..config import settings


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(user_id: int, tenant_ids: list[int], platform_role: str = "user") -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "tenants": [str(t) for t in tenant_ids],
        "role": platform_role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def decode_access_token(token: str) -> dict:
    return jwt.decode(token, settings.jwt_secret, algorithms=["HS256"])


def _aad(tenant_id: int) -> bytes:
    return f"tenant:{tenant_id}".encode("utf-8")


def encrypt_credential(plaintext: str, tenant_id: int) -> str:
    nonce = os.urandom(12)
    cipher = AESGCM(settings.credential_key_bytes)
    encrypted = cipher.encrypt(nonce, plaintext.encode("utf-8"), _aad(tenant_id))
    return base64.urlsafe_b64encode(nonce + encrypted).decode("ascii")


def decrypt_credential(ciphertext: str, tenant_id: int) -> str:
    raw = base64.urlsafe_b64decode(ciphertext.encode("ascii"))
    nonce, encrypted = raw[:12], raw[12:]
    cipher = AESGCM(settings.credential_key_bytes)
    return cipher.decrypt(nonce, encrypted, _aad(tenant_id)).decode("utf-8")
