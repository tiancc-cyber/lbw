"""上线入口与新库验收。使用独立进程，避免污染开发实例的环境和会话。"""
import os
from pathlib import Path
import subprocess
import sys

import pytest

from app.config import settings
from app.deploy import ftp


def test_production_guards(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "debug", True)
    with pytest.raises(RuntimeError, match="DEBUG"):
        settings.validate_production()
    monkeypatch.setattr(settings, "debug", False)
    monkeypatch.setattr(settings, "jwt_secret", "change-this-in-production")
    with pytest.raises(RuntimeError, match="JWT_SECRET"):
        settings.validate_production()


def test_production_ftps_only(monkeypatch):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "ftps_hosts", "example.com:21")
    steps = []

    class Server:
        def connect(self, *args, **kwargs):
            steps.append("connect")
        def login(self, *args):
            steps.append("login")
        def prot_p(self):
            steps.append("data tls")

    monkeypatch.setattr(ftp, "FTP_TLS", lambda context: Server())
    with pytest.raises(ValueError):
        ftp.connect_ftp({"host": "invalid.example.com"})
    assert not steps
    ftp.connect_ftp({"host": "example.com", "username": "demo", "password": "test"})
    assert steps == ["connect", "login", "data tls"]


def test_fresh_install(tmp_path):
    env_path = tmp_path / "server.env"
    backend = Path(__file__).resolve().parents[1]
    generate = [sys.executable, str(backend.parent / "deploy/new_env.py"), str(env_path)]
    subprocess.run(generate, check=True)
    assert subprocess.run(generate).returncode != 0
    env = os.environ.copy()
    for line in env_path.read_text().splitlines():
        k, v = line.split("=", 1)
        env[k] = v.replace("/var/lib/content-ops", str(tmp_path))
    for sub in ("sites", "storage", "archive", "preview"):
        (tmp_path / sub).mkdir()
    check = """
from unittest.mock import patch
import secrets
from fastapi.testclient import TestClient
from tools.production import initialize, check
from tools import seed
from app.main import app
password = secrets.token_urlsafe(20)
with patch('builtins.input', side_effect=['测试租户','operator']), patch('tools.production.getpass',return_value=password):
    initialize()
with patch('tools.production.shutil.which', return_value='/usr/bin/pandoc'):
    check()
try:
    seed.main()
except RuntimeError:
    pass
else:
    raise AssertionError('production seed')
with TestClient(app, base_url='https://testserver') as c:
    assert c.get('/health').json()=={'status':'ok'}
    for path in ['/docs','/openapi.json','/redoc']:
        assert c.get(path).status_code==404
    assert c.post('/api/auth/bootstrap').status_code==404
    login=c.post('/api/auth/login',json={'account':'operator','password':password})
    assert login.status_code==200 and 'Secure' in login.headers['set-cookie']
    assert login.json()['tenants']==[1]
    headers={'Authorization':'Bearer '+login.json()['access_token']}
    assert c.get('/api/auth/me',headers=headers).json()['is_super_admin']
    bad=c.post('/api/auth/password',headers=headers,json={'old_password':password,'new_password':'short'})
    assert bad.status_code==422 and password not in bad.text and 'short' not in bad.text
    assert bad.json()['detail']=='密码至少 8 位'
    short = secrets.token_hex(4)[:7]
    valid = secrets.token_hex(4)
    for value in [short, '字'*25]:
        denied=c.post('/api/auth/password',headers=headers,json={'old_password':password,'new_password':value})
        assert denied.status_code==422 and value not in denied.text
    assert c.post('/api/auth/password',headers=headers,json={'old_password':password,'new_password':valid}).status_code==200
    assert c.post('/api/auth/login',json={'account':'operator','password':valid}).status_code==200
    assert c.get('/api/distribute/items',headers=headers).json()==[]
    assert c.get('/api/social/accounts',headers=headers).json()==[]
"""
    subprocess.run([sys.executable, "-c", check], cwd=backend, env=env, check=True, timeout=40)


def test_single_lbw_init_command(tmp_path):
    backend = Path(__file__).resolve().parents[1]
    env_path = tmp_path / "server.env"
    subprocess.run([sys.executable, str(backend.parent / "deploy/new_env.py"), str(env_path)], check=True)
    env = os.environ.copy()
    for line in env_path.read_text().splitlines():
        key, value = line.split("=", 1)
        env[key] = value.replace("/var/lib/content-ops", str(tmp_path))
    probe = """
import secrets, sys
from unittest.mock import patch
from tools.production import main, SessionLocal, Tenant, SiteConfig, User
sys.argv = ['production', 'init-lbw']
with patch('builtins.input', return_value='operator'), patch('tools.production.getpass', return_value=secrets.token_urlsafe(24)):
    main()
with SessionLocal() as db:
    assert db.query(Tenant).one().name == '陇八味'
    assert db.query(User).one().platform_role == 'super_admin'
    assert db.query(SiteConfig).one().source_path.endswith('/sites/lbw')
"""
    subprocess.run([sys.executable, "-c", probe], cwd=backend, env=env, check=True, timeout=30)

@pytest.mark.parametrize("value,accepted", [("a"*7,False), ("a"*8,True), (" "*8,False), ("字"*24,True), ("字"*25,False)])
def test_new_password_boundaries(value, accepted):
    from app.schemas.dto import PasswordChange, UserUpdate, UserCreate, TenantUserCreate
    from pydantic import ValidationError
    for model, args in [(UserCreate, dict(account="member", password=value)),
                        (TenantUserCreate, dict(account="member", password=value)),
                        (UserUpdate, dict(password=value)),
                        (PasswordChange, dict(old_password="old", new_password=value))]:
        if accepted:
            model(**args)
        else:
            with pytest.raises(ValidationError):
                model(**args)
