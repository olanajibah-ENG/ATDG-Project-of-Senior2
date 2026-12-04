# F6 Spec 03 — Egress proxy image
# Standard-library-only asyncio CONNECT proxy; no pip dependencies.
FROM python:3.11-slim

LABEL atdg.f6="1"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY proxy.py config.py ./

# Non-root user (FR-010)
RUN useradd -r -s /sbin/nologin proxyuser && \
    chown -R proxyuser:proxyuser /app

USER proxyuser

# Default listen port; override via F6_PROXY_LISTEN_PORT env var
EXPOSE 3128

CMD ["python", "proxy.py"]
