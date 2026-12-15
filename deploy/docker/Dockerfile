FROM python:3.12-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PLAYWRIGHT_BROWSERS_PATH=/opt/browsers TZ=Asia/Shanghai
WORKDIR /opt/content-ops
RUN apt-get update && apt-get install -y --no-install-recommends pandoc fonts-noto-cjk libgl1 libglib2.0-0 tzdata && rm -rf /var/lib/apt/lists/*
COPY social-auto-upload/ social-auto-upload/
RUN python -m venv social-auto-upload/.venv && social-auto-upload/.venv/bin/pip install --no-cache-dir -e ./social-auto-upload && social-auto-upload/.venv/bin/patchright install --with-deps chromium && chmod -R a+rX /opt/browsers && mkdir -p /opt/google && ln -s /opt/browsers/chromium-*/chrome-linux64 /opt/google/chrome && rm -rf /var/lib/apt/lists/*
COPY backend/ backend/
RUN pip install --no-cache-dir -e ./backend pypandoc_binary==1.17 && \
    ln -s "$(python -c 'import sysconfig;print(sysconfig.get_path("purelib"))')/pypandoc/files/pandoc" /usr/local/bin/pandoc && \
    echo hello | /usr/local/bin/pandoc --sandbox --fail-if-warnings -f html -t docx >/dev/null
WORKDIR /opt/content-ops/backend
ENV HOME=/var/lib/content-ops
USER 1000:1000
CMD ["sh","-ec","python -m tools.production check && exec python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --workers 1 --no-access-log --no-proxy-headers"]
