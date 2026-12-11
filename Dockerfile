FROM python:3.11.9-slim

WORKDIR /opt/miniwiki

COPY pyproject.toml ./
COPY app/ ./app/
RUN pip install --no-cache-dir .
RUN install -d -o 10001 -g 0 /var/lib/miniwiki

USER 10001
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
