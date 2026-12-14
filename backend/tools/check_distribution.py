"""离线自检。只解析 CLI 参数，不调用登录、检查或提交动作，不读写业务库。"""
from __future__ import annotations

import json
import subprocess
import shutil
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from app.services import distribution_media as media
from app.services import social_upload as sau

# 使用分发组件独立的解释器，验证其真实解析器，而非在应用里复制一个解析器。
PROBE = """
import json,sys
from pathlib import Path
from sau_cli import build_parser
from sau_commands.arguments import resolve_account_file
from patchright.sync_api import sync_playwright
parser = build_parser()
commands = json.load(sys.stdin)
for args in commands:
    parsed = parser.parse_args(args)
    path = Path(resolve_account_file(args[0], parsed.account))
    expected = Path.cwd() / 'cookies' / (args[0] + '_' + parsed.account + '.json')
    if path.resolve() != expected.resolve():
        raise ValueError('账号目录不匹配')
print(f'真实 CLI 参数解析通过，共 {len(commands)} 组命令')
with sync_playwright() as p:
    if not Path(p.chromium.executable_path).is_file():
        raise RuntimeError('缺少 Chromium，请在分发组件环境安装')
    if '--browser' in sys.argv:
        b = p.chromium.launch(channel='chromium',headless=True)
        try:
            page = b.new_page()
            page.set_content('<p>offline</p>')
            if page.locator('p').inner_text() != 'offline':
                raise RuntimeError('离线渲染失败')
            print('Chromium 离线页面正常', b.version)
        finally:
            b.close()
"""


def main():
    root = sau.tool_root().resolve()
    python = sau.venv_python()
    if not root.is_dir() or not (root / 'conf.py').is_file():
        raise RuntimeError('请设置 SOCIAL_UPLOAD_ROOT 并创建 conf.py')
    subprocess.run([sau.sau_command(), '--help'], check=True, cwd=root, env=sau.browser_env(), stdout=subprocess.DEVNULL)
    subprocess.run([python, str(sau.LOGIN_SCRIPT), '--help'], check=True, cwd=root, env=sau.browser_env(), stdout=subprocess.DEVNULL)
    subprocess.run([python, "-c",
                    "import sys; sys.path.insert(0,sys.argv[1]); import verified_publish; verified_publish.install_adapters()",
                    str(Path(__file__).resolve().parent)], check=True, cwd=root, env=sau.browser_env())
    with tempfile.TemporaryDirectory() as tmp:
        # 所有素材及临时凭证隔离在测试目录，真实命令只调用 --help 和 parse_args。
        key = 'douyin-images/1/' + 'a' * 32 + '.png'
        video = 'social-videos/1/' + 'b' * 32 + '.mp4'
        commands = []

        def parse_only(cmd, **kwargs):
            if cmd[1] == "toutiao":
                path = Path(cmd[cmd.index("--content-file") + 1])
                if "#测试#" not in path.read_text(encoding="utf-8"):
                    raise ValueError("今日头条话题未写入")
                return {"returncode": 0, "stdout": '{"success":true,"status":"submitted"}'}
            commands.append(cmd[1:])
            output = '{"success":true,"status":"submitted"}' if cmd[2] == 'upload-article' else 'submitted'
            # 在临时素材被清理前把参数中的文件复制到自检目录。
            for i, value in enumerate(commands[-1]):
                if value.startswith('/') and Path(value).is_file():
                    path = Path(tmp) / Path(value).name
                    path.write_bytes(Path(value).read_bytes())
                    commands[-1][i] = str(path)
            return {'returncode': 0, 'stdout': output}

        def read(name):
            return b'0000ftypisom' if name == video else b'image'

        storage = SimpleNamespace(read=read, url=lambda k: '/files/' + k)
        with (patch.object(sau, 'run_command', parse_only),
              patch.object(sau, 'stage_cookie'), patch.object(sau, 'capture_cookie', return_value=None),
              patch.object(sau, 'clear_cookie_file'), patch.object(sau, 'get_storage', return_value=storage),
              patch.object(media, 'get_storage', return_value=storage)):
            for platform in sorted(media.ARTICLES | media.VIDEOS | {'douyin', 'xiaohongshu', 'kuaishou'}):
                account = SimpleNamespace(platform=platform, id=0, account_key='offline_probe', tenant_id=1)
                if platform == "toutiao":
                    if not shutil.which("pandoc"):
                        raise RuntimeError("今日头条图文需要 Pandoc")
                    subprocess.run([python, str(sau.TOUTIAO_SCRIPT), "--help"], check=True, cwd=root,
                                   env=sau.browser_env(), stdout=subprocess.DEVNULL)
                    media.publish_media(account, dict(platform=platform, mode="article"), "离线参数测试",
                                        "<p>测试正文</p>", "测试正文", [key], ["测试"])
                    print("今日头条独立适配器与话题检查通过")
                    continue
                if platform == 'tencent':
                    subprocess.run([python, str(sau.CHANNELS_SCRIPT), '--help'], check=True, cwd=root,
                                   env=sau.browser_env(), stdout=subprocess.DEVNULL)
                elif platform != 'douyin':
                    commands.append(sau._login_command(account.account_key, platform)[1:])
                commands.append([platform, 'check', '--account', account.account_key])
                mode = sau.platform_meta(platform)['kind']
                if mode == 'image':
                    sau.publish_note(account, '离线参数测试', '测试正文', [key], ['测试'])
                else:
                    target = dict(platform=platform, mode=mode)
                    if platform in media.VIDEOS:
                        target["video_key"] = video
                    if platform in media.DECLARATIONS:
                        target['declaration'] = sorted(media.DECLARATIONS[platform])[0]
                    media.publish_media(account, target, '离线参数测试', '<p>测试正文</p>', '测试正文', [key], ['测试'])
        subprocess.run([python, '-c', PROBE, *sys.argv[1:]], cwd=root, env=sau.browser_env(), check=True,
                       input=json.dumps(commands), text=True, timeout=45)
        print('通过平台', '、'.join(sorted({sau.platform_meta(args[0])['label'] for args in commands})))


if __name__ == '__main__':
    main()
