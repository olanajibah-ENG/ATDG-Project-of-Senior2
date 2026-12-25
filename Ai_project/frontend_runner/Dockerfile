FROM mcr.microsoft.com/playwright/python:v1.55.0-noble

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PLAYWRIGHT_BROWSERS_PATH=/ms-playwright

WORKDIR /app
RUN python -m pip install --no-cache-dir playwright==1.55.0

COPY runner.py /app/runner.py
COPY guard.py /app/guard.py
COPY modes /app/modes

RUN mkdir -p /out && chown -R pwuser:pwuser /out /app
USER pwuser

ENTRYPOINT ["python", "/app/runner.py"]
