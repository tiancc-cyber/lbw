from app.config import settings
from app.database import SessionLocal
from app.models.entities import SiteConfig
from app.services import site_source, renderer
from app.api.site import upsert_site
from app.schemas.dto import SiteConfigCreate


def test_dynamic_directory(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, 'site_source_dir', str(tmp_path / 'sites'))
    monkeypatch.setattr(settings, 'deploy_local_dir', str(tmp_path / 'preview'))
    monkeypatch.setattr(settings, 'app_env', 'production')
    with SessionLocal() as db:
        for tid in (910, 911):
            root = tmp_path / 'sites' / f'tenant-{tid}'
            assert site_source.allocate_source(db, tid) == str(root)
            site = SiteConfig(tenant_id=tid, site_name='独立官网', source_path=str(root))
            db.add(site)
            db.flush()
            assert site_source.describe_site(db, site).deploy_state == 'pending'
            for rel in ('index.html', 'css/style.css', 'news/index.html'):
                (root / rel).parent.mkdir(exist_ok=True, parents=True)
                (root / rel).touch()
            assert site_source.allocate_source(db, tid) is None
            info = site_source.describe_site(db, site)
            assert info.deploy_state == 'preview'
            if tid == 911:
                assert info.destination.endswith('/tenants/911/site')
        monkeypatch.setattr(site_source, 'mounted', lambda target: str(target) == info.destination)
        assert site_source.describe_site(db, site).deploy_state == 'mounted'
        monkeypatch.setattr(settings, 'deploy_driver', 'ftp')
        assert site_source.describe_site(db, site).deploy_state == 'ftp_pending'


def test_brand_and_url(monkeypatch):
    with SessionLocal() as db:
        db.info['tenant_id'] = 915
        monkeypatch.setattr(db, 'commit', db.flush)
        info = upsert_site(SiteConfigCreate(site_name='新品牌', site_url='www.example.org/',
            brand_json={'domain': 'https://old.invalid', 'default_cover': 'custom.jpg'}), db, {'tenant_id':915})
        assert info.site_url == info.domain == info.brand_json['domain'] == 'https://www.example.org'
        assert info.brand_json['default_cover'] == 'custom.jpg'
        page = renderer.render_detail_html(dict(title='测试', slug='test', category='资讯', publish_date=None), info.brand_json)
        assert 'https://www.example.org/news/test.html' in page and '新品牌' in page
        for marker in ('陇八味', '鼎盛天下', '津ICP', '16739327777', 'dstx-lbw.com'):
            assert marker not in page
