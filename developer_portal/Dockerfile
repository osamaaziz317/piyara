FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1
WORKDIR /app

COPY requirements.txt .
RUN python -m pip install --no-cache-dir -r requirements.txt \
    && useradd --system --create-home portal \
    && install -d -m 700 -o portal /app/data

COPY portal ./portal
COPY container_config.py ./portal/config.py
COPY templates ./templates
COPY static ./static

USER portal
EXPOSE 8000
CMD ["python", "-m", "portal.server"]
