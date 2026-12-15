"""首次上线仅通过本机终端初始化，不创建演示用户。"""
import argparse
from getpass import getpass
from pathlib import Path
import shutil

from app.config import settings
from app.database import SessionLocal, init_db
from app.core.security import hash_password
from app.models.entities import SiteConfig, Tenant, User
from app.schemas.dto import validate_new_password


def initialize(lbw=False):
    init_db()
    with SessionLocal() as db:
        if db.query(User).first() or db.query(Tenant).first():
            raise SystemExit("数据库已有用户或租户，取消初始化。升级请使用 check。")
        tenant = "陇八味" if lbw else input("首个正式租户名称（含品牌名） ").strip()
        account = input("新平台管理员账号 ").strip()
        if not 1 <= len(tenant) <= 128 or not 1 <= len(account) <= 128:
            raise SystemExit("租户名或管理员账号长度无效")
        password = getpass("新管理员密码（至少 8 位） ")
        if password != getpass("确认密码 "):
            raise SystemExit("两次密码不一致")
        try:
            validate_new_password(password)
        except ValueError as exc:
            raise SystemExit(str(exc)) from None
        if password.casefold() == account.casefold():
            raise SystemExit("密码不能与账号相同")
        customer = Tenant(name=tenant)
        db.add(customer)
        db.flush()
        site = SiteConfig(tenant_id=customer.id, site_name=tenant,
                          brand_json={"brand_name": tenant, "site_name": tenant})
        if lbw:
            site.domain = site.site_url = "https://www.dstx-lbw.com"
            site.source_path = str(Path(settings.site_source_dir) / "lbw")
            site.target_path = "site"
            site.brand_json.update(site_url=site.site_url, domain=site.domain,
                                   default_cover="assets/news-header.webp")
        db.add(site)
        db.add(User(account=account, platform_role="super_admin", display_name="平台管理员",
                    password_hash=hash_password(password)))
        db.commit()
        print(f"已创建平台管理员及正式租户，租户 ID {customer.id}。请在客户系统配置独立官网目录。")


def check():
    from app.services.site_source import check_site_root
    errors = []
    with SessionLocal() as db:
        if not db.query(User).filter_by(platform_role="super_admin", status=1, deleted_at=None).first():
            errors.append("缺少启用的平台管理员")
        for site in db.query(SiteConfig).filter_by(status=1, deleted_at=None):
            if not site.source_path:
                print(f"提示：租户 {site.tenant_id} 尚未绑定官网，可以保存草稿。")
                continue
            root = check_site_root(db, site.tenant_id, site.source_path)
            if root == Path(settings.site_source_dir).resolve() / f"tenant-{site.tenant_id}" and not root.exists():
                print(f"提示：租户 {site.tenant_id} 待接入官网。")
                continue
            for rel in ("index.html", "news/index.html", "css/style.css"):
                if not (root / rel).is_file():
                    errors.append(f"租户 {site.tenant_id} 的官网缺少 {rel}")
    for path in [settings.site_source_dir, settings.storage_local_dir, settings.news_archive_dir,
                 settings.deploy_local_dir]:
        if not Path(path).is_dir():
            errors.append(f"缺少目录 {path}")
    if not shutil.which("pandoc"):
        errors.append("缺少 Pandoc，头条带图文档无法导入")
    if errors:
        raise SystemExit("\n".join(errors))
    print("生产配置、管理员和目录检查通过。请另行执行分发自检和官网验收。")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["init", "init-lbw", "check"])
    args = parser.parse_args()
    if not settings.production:
        raise SystemExit("请先指定 APP_ENV=production 并加载生产环境变量")
    if args.action != "check":
        initialize(lbw=args.action == "init-lbw")
    else:
        check()


if __name__ == "__main__":
    main()
