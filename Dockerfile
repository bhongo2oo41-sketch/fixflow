FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app
COPY extract.py ./
COPY pages ./pages

# The database lives on a persistent disk mounted at /data (see render.yaml).
ENV FIXFLOW_DB=/data/fixflow.db
ENV FIXFLOW_HTTPS_ONLY=1

# Hosts set PORT; default to 8000 for local runs.
CMD sh -c "python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}"
