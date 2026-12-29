FROM python:3.11-slim
WORKDIR /app
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg libgl1 libglib2.0-0 && rm -rf /var/lib/apt/lists/*
COPY requirements*.txt .
RUN pip install --no-cache-dir -r requirements.txt -r requirements-ocr.txt
COPY alembic.ini .
COPY migrations/ migrations/
COPY goclip/ goclip/
COPY deployments/schema.sql deployments/schema.sql
COPY internal/httpapi/web/ internal/httpapi/web/
EXPOSE 8080
CMD ["python", "-m", "uvicorn", "goclip.main:app", "--host", "0.0.0.0", "--port", "8080"]
