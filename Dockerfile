FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DDONGLE_HOME=/data \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl ffmpeg fontconfig fonts-noto-cjk libatomic1 \
    && mkdir -p /usr/share/fonts/truetype/ddongle \
    && curl -fsSL -o /usr/share/fonts/truetype/ddongle/Pretendard-Regular.otf https://github.com/orioncactus/pretendard/raw/main/packages/pretendard/dist/public/static/Pretendard-Regular.otf \
    && curl -fsSL -o /usr/share/fonts/truetype/ddongle/Pretendard-Bold.otf https://github.com/orioncactus/pretendard/raw/main/packages/pretendard/dist/public/static/Pretendard-Bold.otf \
    && curl -fsSL -o /usr/share/fonts/truetype/ddongle/Pretendard-ExtraBold.otf https://github.com/orioncactus/pretendard/raw/main/packages/pretendard/dist/public/static/Pretendard-ExtraBold.otf \
    && fc-cache -fv \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 --shell /usr/sbin/nologin ddongle \
    && mkdir -p /app /data \
    && chown -R 10001:10001 /app /data

WORKDIR /app
COPY requirements.txt ./requirements.txt
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements.txt \
    && python -m playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright \
    && rm -rf /var/lib/apt/lists/*

COPY --chown=10001:10001 shared ./shared
COPY --chown=10001:10001 services ./services
COPY --chown=10001:10001 dashboard ./dashboard

USER 10001:10001
EXPOSE 8000
CMD ["python", "-m", "uvicorn", "services.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
