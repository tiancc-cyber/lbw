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
    assert c.get('/api/distribute/items',headers=headers).json()==[]
    assert c.get('/api/social/accounts',headers=headers).json()==[]
"""
    subprocess.run([sys.executable, "-c", check], cwd=backend, env=env, check=True, timeout=40)
