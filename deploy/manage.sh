#!/bin/sh
# 在服务器以 contentops 运行，配置由 root 管理。不得以交互参数传入密钥。
set -eu
umask 077
cd /opt/content-ops/backend
set -a
. /etc/content-ops.env
set +a
export HOME=/var/lib/content-ops
python=/opt/content-ops/venv/bin/python
case "${1:-check}" in
    init) exec "$python" -m tools.production init ;;
    check)
        "$python" -m tools.production check
        "$python" -m tools.check_distribution --browser
        exec "$SOCIAL_UPLOAD_ROOT/.venv/bin/python" tools/test_toutiao_offline.py
        ;;
    *) echo "Usage: sh manage.sh init|check" >&2; exit 2 ;;
esac
